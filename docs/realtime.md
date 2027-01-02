# Real-time updates

CS-CAS tells clients about changes as they happen: holds, bookings, cabin statuses, prices and discounts
(spec.html 8). A client listens on the WebSocket at `/ws`, or, where it can't keep a socket open, polls
`GET /api/realtime/events`. Both need the permission `realtime.subscribe`.

OpenAPI can't describe WebSockets, so this page does. The code is in `realtime/consumers.py` (the socket) and
`common/realtime.py` (rooms, events and their history).

## Rooms

Events are sent to rooms, and a client hears the rooms it is in.

| Room             | What it hears                                                    | Listening needs |
|------------------|------------------------------------------------------------------|-----------------|
| `sailing:{id}`   | Holds, bookings, cabin statuses and prices on the sailing        | `sailings.view` |
| `ship:{id}`      | The same, for every sailing of the ship                          | `ships.view`    |
| `company`        | Discounts                                                        | nothing more    |
| `user:{your id}` | What is meant for you alone                                      | nothing more    |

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
{"type": "ready", "user_id": "5b0c…", "rooms": ["company", "user:5b0c…"]}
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

The discount events go to `company`. A `pricing.updated` `summary` is the price that now applies: `category_id` and
`deck` (a bulk price's target; `null` for an override), `base_per_pax`, `single_multiplier` and `currency`. It is
`null` when a price was removed (the cabins are priced by something else again) and for margins. Clients reload the
prices of the cabins named.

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
