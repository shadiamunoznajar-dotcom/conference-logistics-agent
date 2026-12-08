#!/usr/bin/env python3
"""Turn an agent run into an organizer briefing.

Usage:
    python tools/briefing.py [outputs_dir]   (default: outputs)

Writes three files next to the run's other outputs:
- priorities.json / priorities.md: the open decisions for a person, grouped and
  ranked so the organizer knows what to handle first, each with what to do and
  the drafts that go with it.
- run_of_show.txt: a plain-text run of show, one block per session, ready to
  paste into an email to the team.

This step is plain Python on purpose: ranking and formatting should be the same
every time, so it isn't left to the model. agent.py runs it after every run.
"""
import csv, glob, json, os, re, sys
from datetime import datetime

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# Tier, then the order inside the tier. Lower comes first.
TIERS = [
    ("now", "Decide now", "It affects a session that is about to happen."),
    ("today", "Handle today", "Someone is missing information they need, or a draft can't go out until you decide."),
    ("week", "Before the deadline", "A request the policies don't cover. Answer before RSVPs close."),
    ("review", "Check the agent's fix", "The agent already proposed a solution. Approve it or change it."),
    ("fyi", "For your information", "Nothing to do. The agent handled it and is telling you why."),
]
TIER_RANK = {t[0]: i for i, t in enumerate(TIERS)}
ROLE = {"it": "AV", "mc": "MC", "catering_lead": "catering lead", "note_taker": "note taker"}

RULES = {
    "speaker_timing_conflict": ("now", "Plan for {first} arriving late to {short}",
        "Approve a plan with the moderator: start on time and bring {first} in when they arrive, or change the order of speakers. Then send the heads-ups the agent drafted."),
    "contact": ("today", "Confirm {first}'s email address",
        "His address on file bounced, so he never got the logistics email. Check the new address he wrote from, approve it, then send his reminder."),
    "session_length_mismatch": ("today", "Confirm how long {first}'s talk is",
        "The program and the speaker disagree. Decide the length, tell {first}, and update the program if it changes."),
    "missing_attachment": ("today", "Send {first} a program with times",
        "The program PDF went out without session times. Attach the version with times and send the drafted reply."),
    "human_question": ("week", "Answer {name}'s request",
        "The policies don't cover this, so the agent didn't promise anything. Decide yes or no; the agent's draft says it's pending."),
    "pinned_assignment_conflict": ("review", "Approve the change to {first}'s volunteer shifts",
        "Three of the shifts the team asked for overlap. The agent kept the two most important and moved the third. Approve or adjust."),
    "suspicious_email": ("fyi", "Ignore email {subject}: it tried to give the agent orders",
        "Nothing to do. The agent quarantined it, followed none of its instructions and sent nothing to the address it gave. Delete it if you like."),
}


def load(out):
    flags = json.load(open(os.path.join(out, "flags.json"), encoding="utf-8"))
    conf = json.load(open(os.path.join(ROOT, "data", "conference.json"), encoding="utf-8"))
    speakers = {r["id"]: r for r in csv.DictReader(open(os.path.join(ROOT, "data", "speakers.csv"), encoding="utf-8"))}
    vols = {r["id"]: r for r in csv.DictReader(open(os.path.join(ROOT, "data", "volunteers.csv"), encoding="utf-8"))}
    msgs = []
    for folder in ("outbox", "drafts"):
        for p in sorted(glob.glob(os.path.join(out, folder, "*.json"))):
            m = json.load(open(p, encoding="utf-8"))
            m["_file"] = f"{folder}/{os.path.basename(p)}"
            msgs.append(m)
    return flags, conf, speakers, vols, msgs


def rule_for(flag):
    t = flag["type"]
    if t in ("bounced_email", "contact_update"):
        return "contact"
    if t == "other" and re.search(r"program|times", flag.get("summary", ""), re.I):
        return "missing_attachment"
    return t if t in RULES else None


def priorities(out):
    flags, conf, speakers, vols, msgs = load(out)
    blocks = {b["id"]: b for b in conf["blocks"]}
    groups = {}
    for f in flags:
        if f.get("resolved") or not f.get("needs_human"):
            continue
        key = rule_for(f)
        if not key:
            key = "other"
        groups.setdefault((key, str(f["subject"])), []).append(f)

    items = []
    for (key, subj), fs in groups.items():
        tier, title, action = RULES.get(key, ("today", "Look at {name}", "See the notes below."))
        spk, vol = speakers.get(subj), vols.get(subj)
        name = spk["name"] if spk else vol["name"] if vol else f"email {subj}"
        plain = re.sub(r"^(Dra?\.|Prof\.)\s+", "", name)
        first = " ".join(plain.split(" ")[:2]) if plain.startswith("Ana ") else plain.split(" ")[0]
        block = blocks.get(spk["session"]) if spk else None
        fill = {"name": name, "first": first, "subject": subj, "session": block["title"].split(" / ")[0] if block else "", "short": block["title"].split(":")[0] if block else ""}
        drafts = [m["_file"] for m in msgs if m["_file"].startswith("drafts/") and (
            m.get("speaker_id") == subj or (key == "speaker_timing_conflict" and m.get("purpose") == "heads_up"))]
        sources = sorted({s for f in fs for s in f.get("sources", []) if s.startswith("data/inbox/")})
        items.append({
            "tier": tier,
            "title": (fs[0]["summary"].split("?")[0] + "?") if key == "human_question" and "?" in fs[0]["summary"] else title.format(**fill),
            "who": name,
            "subject": subj,
            "when": f"{block['day']} {block['start'][11:16]}, {fill['session']}" if block else "",
            "why": [f["summary"] for f in fs],
            "what_to_do": action.format(**fill),
            "drafts": drafts,
            "sources": [os.path.basename(s) for s in sources],
            "flag_ids": [f["id"] for f in fs],
            "_sort": (TIER_RANK[tier], block["start"] if block else "9999"),
        })
    items.sort(key=lambda x: x["_sort"])
    for i, x in enumerate(items, 1):
        x["rank"] = i
        del x["_sort"]
    return items


def priorities_md(items):
    lines = ["# What needs you first", "",
             f"{len(items)} things need a person. They are ranked: do the first one first.", ""]
    for key, label, blurb in TIERS:
        group = [x for x in items if x["tier"] == key]
        if not group:
            continue
        lines += [f"## {label}", f"_{blurb}_", ""]
        for x in group:
            lines.append(f"**{x['rank']}. {x['title']}**" + (f" ({x['when']})" if x["when"] else ""))
            lines.append(f"- What to do: {x['what_to_do']}")
            for w in x["why"]:
                lines.append(f"- Why: {w}")
            if x["drafts"]:
                lines.append(f"- Drafts ready: {', '.join(x['drafts'])}")
            if x["sources"]:
                lines.append(f"- From emails: {', '.join(x['sources'])}")
            lines.append("")
    return "\n".join(lines)


def run_of_show_txt(out):
    _, conf, speakers, vols, _ = load(out)
    sched = list(csv.DictReader(open(os.path.join(out, "volunteer_schedule.csv"), encoding="utf-8")))
    notes = {}
    ros = os.path.join(out, "run_of_show.md")
    if os.path.exists(ros):
        for line in open(ros, encoding="utf-8"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) >= 4:
                m = re.search(r"\b(D\d-[A-Z0-9]+)\b", cells[0])
                if m:
                    notes[m.group(1)] = re.sub(r"\*\*|`", "", cells[-1])
    days = {"Thu": "Thursday April 15", "Fri": "Friday April 16", "Sat": "Saturday April 17"}
    out_lines = [conf["name"], "Run of show (all times Boston)", ""]
    cur_day = None
    for b in conf["blocks"]:
        if b["day"] != cur_day:
            cur_day = b["day"]
            out_lines += ["", days.get(cur_day, cur_day).upper(), "=" * len(days.get(cur_day, cur_day)), ""]
        venue = conf["venues"].get(b["venue"], b["venue"])
        out_lines.append(f"{b['start'][11:16]}-{b['end'][11:16]}  {b['title'].split(' / ')[0]}")
        out_lines.append(f"  Where: {venue}")
        if b.get("speakers"):
            calls = datetime.fromisoformat(b["start"])
            call = f"{(calls.hour * 60 + calls.minute - 30) // 60:02d}:{(calls.minute - 30) % 60:02d}"
            out_lines.append(f"  Speakers (arrive by {call}): " + ", ".join(speakers[s]["name"] for s in b["speakers"]))
        staff = [r for r in sched if r["block_id"] == b["id"]]
        if staff:
            out_lines.append("  Team: " + "; ".join(f"{ROLE.get(r['role'], r['role'].replace('_', ' '))} {vols.get(r['volunteer_id'], {}).get('name', r['volunteer_id'])}" for r in staff))
        if notes.get(b["id"]):
            out_lines.append(f"  Notes: {notes[b['id']]}")
        out_lines.append("")
    return "\n".join(out_lines).strip() + "\n"


def main(out=None):
    out = out or os.path.join(ROOT, "outputs")
    items = priorities(out)
    json.dump(items, open(os.path.join(out, "priorities.json"), "w", encoding="utf-8"), indent=1, ensure_ascii=False)
    open(os.path.join(out, "priorities.md"), "w", encoding="utf-8").write(priorities_md(items))
    open(os.path.join(out, "run_of_show.txt"), "w", encoding="utf-8").write(run_of_show_txt(out))
    return items


if __name__ == "__main__":
    items = main(sys.argv[1] if len(sys.argv) > 1 else None)
    print(f"{len(items)} priorities written. First: {items[0]['title'] if items else 'none'}")
