#!/usr/bin/env python3
"""Chat with No-Spoiler Tutor.

  python agent_cli.py                 # chat as student S-001
  python agent_cli.py --student S-002 # chat as another student
  python agent_cli.py -p "..."        # one question, then exit

Inside the chat:  /new  fresh session   /quit  exit
When the tutor asks to reveal a full solution, YOU play the teacher and approve or deny.
"""
import argparse
import os
import time

from harness_client import HarnessClient, new_session_id, save_transcript

BANNER = r"""
  _   _            ____                  _ _             _____      _
 | \ | | ___      / ___| _ __   ___  (_) | | ___ _ __  |_   _|   _| |_ ___  _ __
 |  \| |/ _ \ ____\___ \| '_ \ / _ \ | | | |/ _ \ '__|   | || | | | __/ _ \| '__|
 | |\  | (_) |_____|__) | |_) | (_) || | | |  __/ |      | || |_| | || (_) | |
 |_| \_|\___/     |____/| .__/ \___/ |_|_|_|\___|_|      |_| \__,_|\__\___/|_|
                        |_|          earn your hints. the answer key never leaves the vault.
"""


def teacher_approver(args):
    print("\n" + "=" * 70)
    print(" TEACHER APPROVAL REQUIRED - the tutor wants to reveal a full solution")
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
