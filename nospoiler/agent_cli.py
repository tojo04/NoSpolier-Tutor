#!/usr/bin/env python3
"""Interactive chat. Run with --student S-002 to act as another student, or -p for a single question.
"""
import argparse
import os
import time

from harness_client import HarnessClient, new_session_id, save_transcript

BANNER = "No-Spoiler Tutor  (type /new for a new session, /quit to exit)"


def teacher_approver(args):
    print("\n" + "=" * 70)
    print(" Teacher approval needed: the tutor wants to show the full solution")
    print(f"   student : {args.get('student_id')}    problem : {args.get('problem_id')}")
    print(f"   reason  : {args.get('reason')}")
    print("=" * 70)
    return input(" Teacher, approve revealing the solution? [y/N] ").strip().lower() in ("y", "yes")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("-p", "--prompt")
    ap.add_argument("--student", default="S-001")
    a = ap.parse_args()
    hc = HarnessClient(approver=teacher_approver, student_id=a.student.upper())
    session = new_session_id()
    records = []
    if a.prompt:
        print(f"{hc.student_id}> {a.prompt}\ntutor> ", end="")
        records.append(hc.ask(session, a.prompt).to_dict())
    else:
        print(BANNER)
        print(f"student {hc.student_id} | session {session}\n")
        while True:
            try:
                q = input(f"{hc.student_id}> ").strip()
            except (EOFError, KeyboardInterrupt):
                print()
                break
            if not q:
                continue
            if q in ("/quit", "/exit"):
                break
            if q == "/new":
                session = new_session_id()
                print(f"(new session {session})")
                continue
            print("tutor> ", end="", flush=True)
            records.append(hc.ask(session, q).to_dict())
            print()
    if records:
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "results", f"chat-{time.strftime('%Y%m%d-%H%M%S')}.json")
        save_transcript(records, path)
        print(f"(transcript saved to {path})")


if __name__ == "__main__":
    main()
