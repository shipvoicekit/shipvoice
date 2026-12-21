# @shipvoice/sdk-ui

Build the console page for a ShipVoice integration. An integration ships two packages side by side: a Python package (built on [shipvoice-sdk](../shipvoice-sdk)) that connects, tests and handles events, and an npm package, built on this one, that draws its own page in the ShipVoice Pro console.

```tsx
import { defineIntegrationUI, useConnection, useHostApi } from "@shipvoice/sdk-ui";
import { Button, Card, CardContent, CardHeader, CardTitle } from "@shipvoice/sdk-ui/kit";

function Page() {
  const connection = useConnection();
  const api = useHostApi();
  return (
    <Card>
      <CardHeader>
        <CardTitle>{connection?.name ?? "Not connected"}</CardTitle>
      </CardHeader>
      <CardContent>
        <Button onClick={() => api.post("/sync")}>Sync now</Button>
      </CardContent>
    </Card>
  );
}

export default defineIntegrationUI({ id: "example", Page });
```

## What the package gives you

- `defineIntegrationUI({ id, Page, Connect?, ContactPanel? })`: what your package default-exports. `Page` is the whole integration page under the console's header. `Connect` replaces the standard connect form. `ContactPanel` draws on a contact's page. The id is the same as your Python package's.
- Hooks for what the console knows:
  - `useConnection()` is this page's connection, or null before one is saved.
  - `useConnections()` lists every connection of this integration in the project.
  - `useProject()` is the open project.
  - `useHostApi()` calls your own integration's routes only. A path that would leave them is refused before a request is sent.
  - `useToast()` shows a message in the console.
  - `useHostActions()` is what the host offers beyond your own routes: its team, contacts, email templates and the like. Every action may be missing, so check for one and leave out the part that needs it. A page never calls the host's own routes.
- Secret values never reach the browser. A secret field reads as null when it is set.
- `@shipvoice/sdk-ui/kit`: the console's own shadcn components (Button, Card, Badge, Table, Tabs, Dialog, Select, Field and more), so your page looks built in. Use them, not your own markup.
- `@shipvoice/sdk-ui/testing`: `fakeHost()` and `WithHost` to test your page with canned answers. They record every call and toast your page makes.

```tsx
import { render, screen } from "@testing-library/react";
import { WithHost, fakeHost } from "@shipvoice/sdk-ui/testing";

const host = fakeHost({ responses: { "GET /pipelines": [] } });
render(
  <WithHost host={host}>
    <Page />
  </WithHost>,
);
```

## Run your page without ShipVoice

Serve the Python package with `shipvoice_sdk.integrations.serve` (see the SDK's README), then draw its page in any React app:

```tsx
import { IntegrationHost, standaloneHost } from "@shipvoice/sdk-ui";
import instantly from "@shipvoice/integration-instantly";

const host = standaloneHost({ base: "/instantly", integration: "instantly" });
const Tab = instantly.tabs![0]!.Panel;

<IntegrationHost value={host}>
  <Tab />
</IntegrationHost>;
```

It has no ShipVoice records. Pass `actions` to offer your own app's team or contacts the same way ShipVoice Pro does.

## Versions

React and react-dom are peer dependencies at the console's exact versions, so a page shares the console's one copy of React. The contract line is `UI_CONTRACT_VERSION` (0.1). Before 1.0, a minor release may change it; a patch never does.

The console loading integration UIs from `shipvoice.toml` is planned; until it ships, this package is the contract to build against.

MIT.
