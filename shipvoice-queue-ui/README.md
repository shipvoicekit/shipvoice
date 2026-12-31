# @shipvoice/queue-ui

React blocks for a live call queue: who is on the line, who waits and for how long, and which teammate has which call. They read [`shipvoice.queue`](https://github.com/shipvoicekit/shipvoice#call-queue), or any data you map to the same shape.

![The queue page, with sample calls](https://raw.githubusercontent.com/shipvoicekit/shipvoice/main/docs/assets/queue.png)

## Install

You need React 19.2 and Tailwind CSS 4.

```sh
npm install @shipvoice/queue-ui
```

In your CSS, after Tailwind:

```css
@import "tailwindcss";
@import "@shipvoice/queue-ui/styles.css";
@import "@shipvoice/queue-ui/theme.css";
```

`theme.css` holds the colours under shadcn's names. Leave it out if your app has a shadcn theme, and add the ones yours lacks: `--success`, `--success-soft`, `--warning`, `--warning-soft` and the four `--viz` colours.

## The whole page

Serve the queue's data on your machine:

```sh
shipvoice-sdk queue serve front-desk --seats 8
```

Then draw it:

```tsx
import { pollingSource, QueuePage, QueueProvider } from "@shipvoice/queue-ui";

const server = "http://127.0.0.1:8090";
const source = pollingSource(`${server}/queue`);

export function CallQueue() {
  return (
    <QueueProvider source={source}>
      <QueuePage serverUrl={server} />
    </QueueProvider>
  );
}
```

## Only the parts you want

Put any of these inside one `QueueProvider`:

| Block           | Shows                                                 |
| --------------- | ----------------------------------------------------- |
| `QueuePage`     | A header, then everything below in tabs               |
| `QueueBoard`    | The five live blocks together                         |
| `QueueOverview` | Waiting now, seats in use, hours, and both over time  |
| `SeatMap`       | Every caller as a figure, coloured by who has them    |
| `WaitingList`   | Who waits, for whom, and for how long                 |
| `Callbacks`     | Who gets a callback, in line order, and when it rings |
| `Team`          | Which teammate has which call                         |
| `QueueWebhooks` | The events the queue sends and takes, with examples   |
| `QueueSettings` | What the server runs with, read only                  |

`WaitingList` and `QueueBoard` take `renderCaller`, for a link to your CRM under the name. `useQueue()` gives you the snapshot for a block of your own.

Nothing here changes a call. The blocks only show what happens.

## In production

`GET /queue` answers with callers' names and numbers, so the server wants `SHIPVOICE_QUEUE_TOKEN` as a Bearer token. Keep that token out of the browser: ask for the data through your own backend, after you check who is signed in. In Next.js:

```ts
// app/api/queue/route.ts
export async function GET() {
  await requireUser(); // your own check
  const answer = await fetch(`${process.env.QUEUE_SERVER}/queue`, {
    headers: { Authorization: `Bearer ${process.env.SHIPVOICE_QUEUE_TOKEN}` },
    cache: "no-store",
  });
  return new Response(answer.body, {
    status: answer.status,
    headers: { "Content-Type": "application/json" },
  });
}
```

The page then uses `pollingSource("/api/queue")`.

## Your own data

`pollingSource(url, { map })` turns any JSON into a `QueueSnapshot`. For a WebSocket or a store, write a source: an object with `subscribe(onData, onError)` that returns what stops it.

## Work on it

```sh
bun install
bun run demo    # reads the server above; /sample.html has made-up data, ?closed for after hours
bun run test
```
