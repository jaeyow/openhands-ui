# Software Factory

A web app that takes one feature at a time from idea to a draft pull request, using AI agents, for any of the **Products** the Owner has added.

## Work

**Product**:
A repository the factory builds features for, with its branch and its build, test and run commands. The Owner adds, edits and removes Products in the app; there can be many, and each **Feature** belongs to exactly one (ADR 0007).
_Avoid_: Project, app, repo (when meaning the target)

**Feature**:
One unit of requested change to the **Product**, taken from idea through **Spec** and **Tickets** to a single **Pull Request**.
_Avoid_: Epic, story, request

**Spec**:
The written description of a **Feature**, produced by the **Orchestrator** and approved by the **Owner** before any **Ticket** exists.
_Avoid_: PRD, requirements doc

**Ticket**:
One small, independently verifiable slice of a **Feature**, worked through the **Stages** in order.
_Avoid_: Task, card, issue

**Stage**:
A fixed step a **Ticket** passes through: To do, In progress, Reviewing, Verifying, Completed. Only factory code moves a **Ticket** between **Stages**.
_Avoid_: Status, column, phase

**Gate**:
A check in factory code that must pass before a **Ticket** or **Feature** may leave a **Stage**, such as passing tests or an approval.
_Avoid_: Checkpoint, rule

**Approval**:
A decision by the **Owner**, with an optional reason, at the **Spec**, **Ticket set** or **Pull Request** screen.
_Avoid_: Sign-off, confirmation

**Feature Status**:
Where a **Feature** stands overall: active, waiting on me, paused, abandoned or completed.
_Avoid_: State, phase

## Agents

**Owner**:
The single human user of the factory.
_Avoid_: User, admin

**Orchestrator**:
The agent that plans, talks to the **Owner**, and receives every other agent's report. It proposes actions; factory code decides.
_Avoid_: Manager, planner, supervisor

**Developer**, **Reviewer**, **Verifier**:
The three separate agent roles that write a **Ticket**'s change, read it critically, and prove it works by running the **Product**.
_Avoid_: Coder, tester, QA

**Agent Run**:
One recorded execution of an agent on a **Ticket** or **Feature**, with its agent, model, time, tokens and cost.
_Avoid_: Session, job, task

**Agent Engine**:
The replaceable system that actually runs agents. Version one uses the OpenHands agent server.
_Avoid_: Backend, runtime

**Profile**:
A named kind of agent the **Agent Engine** can start: default (Qwen4), Claude Code, or omp.
_Avoid_: Model, bot

**Route**:
The choice of **Profile** for a **Ticket**, with the recorded reason, made by routing rules or overridden by the **Owner**.
_Avoid_: Assignment

**Escalation**:
Moving a **Ticket** to Claude Code, with its history, after two failed test or review rounds.
_Avoid_: Fallback, retry

**Cap**:
A per-**Ticket** or per-**Feature** limit on retries, time, tokens or money. Reaching one stops work and asks the **Owner**.
_Avoid_: Budget, quota

## Output

**Proof**:
The evidence attached to a **Ticket** or **Feature** that it works: test output, logs and screenshots.
_Avoid_: Artifacts, results

**Preview**:
A running copy of the **Product** on the server, reachable by the **Owner**, so they can try a **Feature** before approving.
_Avoid_: Staging, demo

**Pull Request**:
The one draft GitHub pull request for a **Feature**. The **Owner** approves it by marking it ready; the factory never merges it.
_Avoid_: PR (in prose), merge request

**Needs You**:
The indicator shown when any **Feature** is waiting on the **Owner**.
_Avoid_: Notification, alert

**Event**:
An append-only record of something that happened, such as a **Stage** change, a question, or the **Owner**'s answer and reason.
_Avoid_: Log entry, audit row
