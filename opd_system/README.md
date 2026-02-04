# OPD Token Allocation Engine (Django)

This project implements an **OPD token allocation system** that enforces **per-slot hard limits**, supports **elastic capacity** (via delays), and dynamically reallocates tokens across events like **cancellations, no-shows, and emergency insertions**.

## Concepts / Data Model

- **Doctor**: provider receiving tokens.
- **Slot**: fixed time window for a doctor, with a **hard cap** `capacity`.
- **Token**: a patient request, which can be **allocated** into a slot or **waitlisted**.
- **TokenEvent**: an audit trail for allocation changes and reasons (cancel/no-show/preempt/rebalance).

## Run and Installation Setup

```
git clone https://github.com/rishee10/OPD-Token-Allocation-Engine.git
```

* Move into the project:

  ```
  cd OPD-Token-Allocation-Engine
  ```

  ```
  cd opd_system
  ```

* Create Virtual Enviroment and Download all requirements

  ```
  python -m venv venv
  ```

  ```
  venv/Scripts/activate
  ```

  ```
  pip install -r requirements.txt
  ```

* Migrate/Migrations and Run

  ```
  python manage.py makemigrations
  ```
  
  ```
  python manage.py migrate
  ```

  ```
  python manage.py runserver
  ```

* Create Super User

  ```
  python manage.py createsuperuser
  ```


Elasticity is modeled by `Slot.delay_minutes`, which reduces `effective_capacity(slot)`:

- `effective_capacity = floor(capacity * (remaining_minutes / duration_minutes))`
- Never below 0, never above `capacity`.

## Prioritization Logic

Tokens have a `priority_score` based on source:

1. `emergency` (highest)
2. `paid_priority`
3. `follow_up`
4. `walk_in`
5. `online`

Waitlist promotion order is:

- higher `priority_score` first
- earlier `created_at` first
- stable by `id`

## Algorithm (high level)

Core logic lives in `opd/engine.py`.

- **Request (`request_token`)**
  - If a target slot has spare `effective_capacity`: allocate.
  - Else: waitlist against that slot (or earliest slot of the day if no desired slot).
- **Cancellation / No-show**
  - Mark token `cancelled` / `no_show`, then `rebalance_slot` to promote from waitlist.
- **Delay changes**
  - Reduces `effective_capacity` → `rebalance_slot` pushes lowest-priority allocations out to the next slot’s waitlist, then fills from waitlist again.
- **Emergency insertion**
  - If slot is full: preempt the **lowest-priority** allocated token to the next slot’s waitlist, then allocate the emergency token.

## API (JSON, no DRF)

Base URL: `/`

- **GET** `/` — service index
- **GET/POST** `/api/doctors`
  - POST body: `{ "name": "...", "department": "...", "is_active": true }`
- **GET/POST** `/api/slots`
  - POST body: `{ "doctor_id": 1, "date": "2026-02-04", "start_time": "09:00", "end_time": "10:00", "capacity": 10, "delay_minutes": 0 }`
- **POST** `/api/tokens/request`
  - Body:
    - Required: `{ "doctor_id": 1, "source": "online|walk_in|paid_priority|follow_up", "patient_ref": "P123" }`
    - Optional: `desired_slot_id`
    - Optional: `date` (YYYY-MM-DD) for “earliest available on this day” if `desired_slot_id` is omitted
  - Response: `{ "result": { "token_id": 1, "status": "...", "allocated_slot_id": 10|null, "queue_position": 3|null, "note": "..." } }`
- **POST** `/api/tokens/{id}/cancel`
- **POST** `/api/tokens/{id}/no_show`
- **GET** `/api/slots/{id}/roster`
- **POST** `/api/slots/{id}/emergency`
  - Body: `{ "patient_ref": "EMR-1" }`
- **POST** `/api/doctors/{id}/rebalance`
  - Body: `{ "date": "2026-02-04" }`

## Simulation (1 OPD day, 3 doctors)

A ready-made simulation exists:

- `python manage.py simulate_opd_day --seed 42 --date 2026-02-04`

It generates:
- multiple sources (online/walk-in/paid_priority/follow_up)
- demand > capacity (waitlists)
- mid-day delays (reducing effective capacity)
- emergency insertions (preemption)
- random cancellations and no-shows

## Failure Handling / Edge Cases

- **Hard caps**: enforced via `effective_capacity(slot)` and `rebalance_slot`.
- **Over-capacity after delays**: low-priority allocations are moved forward to maintain the cap.
- **No next slot available**: rebalancing/preemption stops (token remains where it is; emergency may remain waitlisted if it cannot be placed).
- **Idempotent cancel/no-show**: repeated calls are safe (no further changes after terminal statuses).


