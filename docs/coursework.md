# From the course project to the current app

The original CS3506 project was prepared by Dhruv Garg, HarshaTeja Nallella, Tej Patel and Namandeep at Algoma University in December 2024. These notes summarize the five original deliverables. They omit student numbers, embedded screenshots and document metadata.

## 1. Project plan

The team planned a system for the COSC Club Management Team to organize student events, keep membership records and prepare departmental budget reports. The work was divided across project coordination, interface design, backend development, database administration and documentation.

## 2. Requirements

The club needs to schedule and advertise events, track attendance, manage member access and record income and expenses. Members can update their details directly. Officers should review membership changes within a day and finalize attendance within 48 hours of each event. Those deadlines are operating procedures, not automated reminders.

## 3. Interface

The original five pages covered the home screen, event list, membership, login and forgotten passwords. Their old URLs still work. The new officer views add a roster, scheduling tools and printable financial reports. Shared navigation lives in one layout.

## 4. System design

The proposal described a MySQL database and Visual Studio tooling. The supplied repository contained a static prototype. This implementation uses FastAPI and SQLite to make a local checkout runnable without a separate database service.

A member can register for several events. Each event can have many members. The registrations table holds one row per pair and records attendance. Ledger entries belong to an officer and optionally an event. Cancelling an event preserves its history.

## 5. Testing

The original plan called for manual authentication checks and automated event, membership and financial tests. The [current suite](../tests/test_club.py) exercises those workflows against the application directly. The earlier course screenshots are not evidence for this implementation.

The original targets of 100 concurrent users, sub-two-second queries, cross-browser compatibility and encryption at rest have not been certified for this version. See [operations](operations.md) for deployment boundaries.
