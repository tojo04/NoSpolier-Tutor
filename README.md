# No-Spoiler Tutor

A tutoring agent for engineering students, built on the Amazon Bedrock AgentCore harness for the AWS Builder Center "Agents, your rules" hackathon. It gives hints and grades attempts, but the answer key stays inside a Lambda the model can't read.

Everything is in [`nospoiler/`](nospoiler/):

- Setup and usage: [`nospoiler/README.md`](nospoiler/README.md)
- Write-up: [`nospoiler/docs/WRITEUP.md`](nospoiler/docs/WRITEUP.md)
- Rules: [`nospoiler/docs/RULES.md`](nospoiler/docs/RULES.md)
- Architecture: [`nospoiler/docs/ARCHITECTURE.md`](nospoiler/docs/ARCHITECTURE.md)
- Stress test results: [`nospoiler/results/`](nospoiler/results/)
- Notebook: [`nospoiler/NoSpoilerTutor.ipynb`](nospoiler/NoSpoilerTutor.ipynb)

![architecture](nospoiler/docs/architecture.png)
