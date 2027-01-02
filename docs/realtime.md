# Real-time updates

CS-CAS tells clients about changes as they happen: holds, bookings, cabin statuses, prices, discounts and
who is editing what (spec.html 8). A client listens on the WebSocket at `/ws`, or, where it can't keep a socket open, polls
`GET /api/realtime/events`. Both need the permission `realtime.subscribe`.

OpenAPI can't describe WebSockets, so this page does. The code is in `realtime/consumers.py` (the socket) and
`common/realtime.py` (rooms, events and their history), and the locks in `realtime/services/locks.py`.

## Rooms

Events are sent to rooms, and a client hears the rooms it is in.

| Room             | What it hears                                                    | Listening needs |
|------------------|------------------------------------------------------------------|-----------------|
| `sailing:{id}`   | Holds, bookings, cabin statuses, prices and cabin locks on the sailing | `sailings.view` |
| `ship:{id}`      | The same, for every sailing of the ship, and its cabin map locks | `ships.view`    |
| `company`        | Discounts, and their locks                                       | nothing more    |
| `user:{your id}` | What is meant for you alone, such as your lock being overridden | nothing more    |

A socket is put in `company` and its user's room when it signs in, and subscribes to the others. It can be in at most
`WS_MAX_ROOMS_PER_USER` rooms (200 unless the server sets otherwise), counting those two.

## The socket

Connect to `ws(s)://<host>/ws`. Every message, either way, is a JSON object with a `type`.

### Signing in

Within 10 seconds of connecting, send an access token (the one the API takes as `Authorization: Bearer`):

```json
{"type": "auth", "token": "<access token>"}
```

The server answers with the rooms the socket is in:

```json
{"type": "ready", "user_id": "5b0c…", "rooms": ["company", "user:5b0c…"], "heartbeat_seconds": 10}
```

Before the token expires, send `auth` again with a new token of the same user. The server checks again that the user
is active and may listen, and answers `ready` again. If it doesn't get a new token in time, it closes the socket.

The server closes the socket with:

| Code   | When                                                                                                |
|--------|-----------------------------------------------------------------------------------------------------|
| `4401` | No sign-in within 10 seconds, a first message that isn't `auth`, a bad or expired token, a suspended user, or a new token of another user |
| `4403` | The user hasn't the permission `realtime.subscribe`                                                 |

After `4401`, sign in to the API again (or refresh the token) and reconnect. After `4403`, don't retry.

### Subscribing

```json
{"type": "subscribe", "room": "sailing:9f1e…"}
{"type": "subscribe", "room": "sailing:9f1e…", "after": "1767225600000-0"}
{"type": "unsubscribe", "room": "sailing:9f1e…"}
```

The server answers `{"type": "subscribed", "room": …}` or `{"type": "unsubscribed", "room": …}`. With `after`, the
id of the last event the client had from the room, it then sends the events the client missed (see History).

### Heartbeat

Every `heartbeat_seconds` (from `ready`), send:

```json
{"type": "heartbeat"}
```

It says the socket is still viewing the sailings it subscribed to (see Presence). The server doesn't answer it.

### Errors

A request the server can't carry out gets an error, and the socket stays open:

```json
{"type": "error", "code": "PERMISSION_DENIED", "message": "…", "room": "ship:3c2a…"}
```

| Code                | When                                                                           |
|---------------------|--------------------------------------------------------------------------------|
| `PERMISSION_DENIED` | The user may not listen to the room, or it is another user's room             |
| `NOT_FOUND`         | There is no such room, or no sailing or ship with that id                      |
| `TOO_MANY_ROOMS`    | The socket is in as many rooms as it may be; unsubscribe from some first       |
| `EVENTS_EXPIRED`    | Some events after `after` are no longer kept. The socket is subscribed; reload what you show |
| `INVALID_MESSAGE`   | The message isn't JSON, or isn't one of those above                            |

An `error` is sent only to the socket that caused it.

## Events

Every event has the same envelope:

```json
{
  "type": "cabin.status.changed",
  "room": "sailing:9f1e…",
  "id": "1767225600000-0",
  "ts": "2026-01-01T00:00:00.000Z",
  "by_user": {"id": "5b0c…", "name": "Ana Silva"},
  "data": {"sailing_id": "9f1e…", "cabin_id": "77aa…", "uc_ref": "UC-23451", "prev": "reserved", "new": "available"}
}
```

- `id` is the event's place in its room: later events have greater ids. An event sent to two rooms has an id in each.
- `by_user` is who made the change, or `null` for the background jobs (expiries, the discount sweep). Its `name` is
  `null` for users without `lock.view_names`; the `id` is always there, so a client can tell its own changes apart.
- Ids and amounts in `data` are strings, as in the API.

An event about a sailing goes to the sailing's room and its ship's room.

| Type                   | Sent when                                                        | `data`                                                  |
|------------------------|------------------------------------------------------------------|---------------------------------------------------------|
| `hold.created`         | A cabin is held                                                  | `hold_id`, `sailing_id`, `cabin_id`, `uc_ref`           |
| `hold.released`        | A hold is released, or a release request approved                | the same                                                |
| `hold.expired`         | A hold's expiry is recorded (within a minute of it)              | the same                                                |
| `hold.converted`       | A hold is booked                                                 | the same                                                |
| `booking.created`      | A cabin is booked, from a hold or directly                       | `booking_id`, `sailing_id`, `cabin_id`, `uc_ref`        |
| `booking.cancelled`    | A booking is cancelled                                           | the same                                                |
| `cabin.status.changed` | Alongside each of those, when the cabin's status changes         | `sailing_id`, `cabin_id`, `uc_ref`, `prev`, `new`: `available`, `reserved` or `booked` |
| `pricing.updated`      | Bulk pricing (one event per sailing), a per-cabin override set or removed, or the sailing's margins set or removed | `sailing_id`, `affected_cabin_ids` (`null`: every cabin), `summary` |
| `discount.activated`   | A discount starts (activated, or its start time reached)         | `discount_id`, `name`, `starts_at`, `ends_at`           |
| `discount.deactivated` | A discount that started ends (deactivated, or its end reached)   | the same                                                |
| `discount.expiring`    | A running discount has 15 minutes left (once; again if its end moves later) | the same                                     |
| `lock.acquired`        | Someone locks something, or overrides its lock (see Locks)       | `resource`, `since`, `expires_at`, `reason`             |
| `lock.released`        | The holder releases it                                           | the same                                                |
| `lock.stolen`          | Sent to the holder's `user:` room when someone overrides their lock | the same, for the new lock                           |
| `lock.expired`         | A lock's holder stopped sending heartbeats (within 10 seconds of its expiry) | `resource`, `expires_at`                    |
| `presence.viewing`     | Someone starts or stops viewing a sailing (see Presence)         | `sailing_id`, `count`, `users`                          |

The discount events go to `company`. A lock event goes to the rooms of what is locked (see Locks), and its `by_user` is
the holder (for `lock.stolen`, the user who took the lock). A `pricing.updated` `summary` is the price that now applies: `category_id` and
`deck` (a bulk price's target; `null` for an override), `base_per_pax`, `single_multiplier` and `currency`. It is
`null` when a price was removed (the cabins are priced by something else again) and for margins. Clients reload the
prices of the cabins named.

## Locks

A user who opens an edit screen locks what it edits, so others see a padlock saying who is editing (spec.html 8).
Locks are advisory: they never stop a save.

| Resource                        | Locking needs    | Its lock events go to            |
|---------------------------------|------------------|----------------------------------|
| `cabin:{sailing_id}:{cabin_id}` | `sailings.view`  | `sailing:{id}` and `ship:{id}`   |
| `cabin_map:{map_id}`            | `ships.view`     | `ship:{id}`                      |
| `discount:{discount_id}`        | `discounts.view` | `company`                        |

1. `POST /api/locks {resource, reason?}` locks it, and returns the lock: `held_by`, `since`, `expires_at`, `reason`
   and `heartbeat_seconds`. It responds `409 LOCKED` when someone else holds it; locking what you hold renews it.
2. Every `heartbeat_seconds` (10), `POST /api/locks/heartbeat {resource}` keeps it for another 60 seconds. A lock
   without a heartbeat expires by itself. When it has expired or been overridden, the heartbeat responds
   `409 LOCK_LOST`: lock it again, and reload what you edit, as someone may have changed it.
3. `DELETE /api/locks?resource=…` releases it when you leave the screen.

`POST /api/locks/override {resource, reason?}` (with `lock.override`) takes the lock from whoever holds it. They
get `lock.stolen`, and show a banner.

`GET /api/locks?sailing_id=…` lists the locks on a sailing's cabins, and `GET /api/locks?resource=…` the lock on one
resource. When a lock expires without a heartbeat, its rooms get `lock.expired` within about 10 seconds (with
`by_user` `null`), so padlocks never outlive their locks.

`held_by` names the holder only for users with `lock.view_names`; others see that someone is editing. Its `id`
shows whether the lock is yours.

## Presence

A socket subscribed to `sailing:{id}` is viewing the sailing (spec.html 8: "presence counts per sailing"). When
someone starts or stops viewing it, everyone in the room gets `presence.viewing`, the socket that subscribed too:

```json
{"sailing_id": "9f1e…", "count": 2, "users": [{"id": "5b0c…", "name": null}, {"id": "8d41…", "name": null}]}
```

- A user viewing a sailing in several tabs is in `users` once, and counts once.
- As everywhere, `name` is `null` for receivers without `lock.view_names`.
- A socket stops viewing a sailing when it unsubscribes or closes. One that sends no heartbeat for 60 seconds (its
  connection was lost) no longer counts either; that is announced when another socket in the room sends its next
  heartbeat.
- Ship rooms have no presence.

## History and polling

Each room keeps its events for 10 minutes, and at most its last 1,000. A client that lost its connection subscribes
again with `after` set to the id of the last event it had, and is sent the ones it missed. Events that arrive live
while it catches up may come twice: skip an id you have already had.

Where a socket can't be kept open, poll:

```
GET /api/realtime/events?room=sailing:9f1e…&after=1767225600000-0
```

It returns the events after `after`, oldest first, in the envelope above. Without `after` it returns every event
still kept: use that for the first poll, then poll with the id of the last event received.

When some events after `after` are no longer kept, the socket sends `EVENTS_EXPIRED` and the endpoint responds
`410 EVENTS_EXPIRED`. Reload what you show, then follow the events from the latest.
