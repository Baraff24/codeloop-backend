# Backend architecture

[Start here](../README.md) · [Browser API](api.md) · [Operations](operations.md)

## Scope of the adaptive tutor

The project implements a focused version of Proposal 1. Learners predict output or complete a
single gap. The server observes submitted answers and explicit hint requests. It uses repeated
errors and first-try success as evidence for offering help or a change of difficulty. A learner
can decline a level change, and asking for help never reduces the XP for an exercise. This
lets the group demonstrate the effect of each rule by replaying a short sequence of events.

The tutor does not infer cognitive load from elapsed time or debugger activity. Timestamps
support ordering, recovery and cooldowns. Easier exercises in the same topic provide recovery
practice. Separate side quests, variable rewards and an instrumented code editor are outside
the implemented scope.

## Module boundaries

CodeLoop is a modular Django application. Django REST Framework receives browser requests.
PostgreSQL is the source of truth for grading, XP, events and decisions. Redis transports Celery
messages. The API, Celery worker and Beat scheduler run as separate processes over the same
database schema.

| Module | Responsibility |
| --- | --- |
| [`accounts`](../app/accounts/) | Verified accounts, browser JWTs with refresh rotation, and CSRF protection |
| [`learning`](../app/learning/) | Exercise content, sessions, answer evaluation and next-exercise selection |
| [`gamification`](../app/gamification/) | First completions and the XP ledger |
| [`telemetry`](../app/telemetry/) | Ordered learning events, idempotent hint requests and dispatch after commit |
| [`adaptation`](../app/adaptation/) | Evidence collection, versioned rules, persisted decisions and recovery |

## Authentication and learning sessions

Django and allauth handle accounts and admin sign-in. The REST API uses dj-rest-auth for
email sign-in, bearer authentication and refresh rotation. Simple JWT provides the
underlying token support. Learning sessions are Django records that track practice, target difficulty
and event order. They are linked to the learner account and are independent of JWT renewal.

## From answer to decision

```mermaid
sequenceDiagram
    participant Browser
    participant API as Django API
    participant DB as PostgreSQL
    participant Queue as Redis
    participant Worker as Celery worker

    Browser->>API: Submit answer with a stable key
    API->>DB: Lock session and check the key
    API->>API: Grade against the authored answer
    API->>DB: Commit attempt, any first-completion XP, and PENDING event
    API->>Queue: Try to publish the event ID after commit
    API-->>Browser: Return grade, awarded XP and event ID
    Queue-->>Worker: Wake the session consumer
    Worker->>DB: Lock session and load the earliest eligible event
    Worker->>DB: Commit decision, any proposal and PROCESSED status
    Browser->>API: Poll by event ID
    API->>DB: Read the event and decision
    API-->>Browser: Return event status and any decision
```

1. [`submit_attempt`](../app/learning/services.py) locks the owned session before checking
   `(session, submission_key)`. An exact replay returns the persisted result even after the
   session closes. A changed exercise or answer with the same key returns HTTP 409.
2. [The answer check](../app/learning/services.py) compares a quiz option ID or guided completion
   with the authored solution. It compares strings and returns feedback on correctness.
3. [`ExerciseProgress`](../app/gamification/models.py) records the first correct completion.
   PostgreSQL enforces one completion per learner and exercise version, including requests from
   different sessions. Total XP is the sum of those records.
4. [`LearningEvent.record`](../app/telemetry/models.py) assigns the next sequence number under the
   session lock. The attempt, reward and event share one transaction. Publishing the event ID
   after commit lets the worker read that transaction's results.
5. [`process_event`](../app/adaptation/services.py) takes the same session lock and consumes
   the earliest event in sequence. A task may arrive twice or arrive before an earlier event.
   The database holds one decision per event. The decision, any level proposal and
   `PROCESSED` status commit together.

The durable event record also serves as a transactional outbox. If publication fails, the
attempt and its event remain available in PostgreSQL. Beat asks a worker to sweep old pending
events every ten seconds. Redis only needs the event ID to wake the consumer.

## Adaptation policy

[The policy](../app/adaptation/policy.py) reads evidence up to the event's session sequence.
A delayed worker therefore evaluates a third mistake using the same attempts as an immediate
worker. Difficulty cooldowns use server receipt timestamps. Hints are authored in advance and
released in order within an exercise and session.

| Rule | When it applies | Effect |
| --- | --- | --- |
| **R1** | The learner explicitly requests help and a hint remains | Release the next hint |
| **R2** | Six consecutive wrong answers on the same exercise since the last correct answer or level choice | Offer one level down at the current target when compatible content exists |
| **R3** | Three consecutive wrong answers on the same exercise since the last correct answer or released hint | Offer a hint without releasing it |
| **R4** | Three distinct exercises at the current level earn a first completion on their first attempt in the session, without a prior released hint, since the last level choice | Offer one level up when compatible content exists |
| **R0** | The event qualifies for no change | Persist the reason and keep the target level |

For a wrong answer, R2 gets priority over R3 when its guards pass. The owner can accept or decline one pending proposal at a time. Both difficulty changes stay
within levels 1–3 and observe a 120-second cooldown after the previous choice, including a decline. A change affects
next-exercise selection. The learner can continue submitting to the current exercise while it
remains active and within the session's topic.

[`select_next_exercise`](../app/learning/services.py) chooses an active, uncompleted exercise at the
requested level and, when set, topic. Prefer an exact skill match when possible, then fall back to difficulty, title and ID. During
adaptation, the candidate must already have been published when the event arrived, and only
completions at or before that time count. Each decision stores the action, rule, policy version
and evidence summary for inspection.

## Event lifecycle

| State | Meaning |
| --- | --- |
| `PENDING` | Saved and awaiting processing, a scheduled retry or an earlier event |
| `PROCESSED` | The decision is committed, including decisions whose action is `NO_CHANGE` |
| `FAILED` | Three processing failures have been recorded. The next events in that session wait for an operator to requeue the failed event |

An admin requeue resets the failure count on the same event. Other sessions continue processing.
See the [recovery runbook](operations.md#recover-a-blocked-session) for logs and the admin path.

## Session consistency

The worker and HTTP commands lock the same LearningSession row. Responding to a level proposal requires an empty event backlog. A choice records the current sequence and server time, starting a fresh evidence window. Closing the session expires the open proposal, and a delayed worker cannot propose a new level on a closed session. Hint offers carry no private content. Only a separate hint request consumes a hint.
