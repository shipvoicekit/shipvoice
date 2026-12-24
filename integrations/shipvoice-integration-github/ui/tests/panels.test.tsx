import "@testing-library/jest-dom/vitest";
import {
  cleanup,
  render,
  screen,
  waitFor,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import {
  fakeHost,
  WithHost,
  type FakeHostOptions,
} from "@shipvoice/sdk-ui/testing";
import type { ReactNode } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import ui, {
  ConnectGithub,
  Triggers,
  Webhook,
  type GithubActions,
} from "../src/index.js";

const api = {
  read: vi.fn<GithubActions["read"]>(),
  connect: vi.fn<GithubActions["connect"]>(),
  switchReleases: vi.fn<GithubActions["switchReleases"]>(),
  switchRepository: vi.fn<GithubActions["switchRepository"]>(),
  remove: vi.fn<GithubActions["remove"]>(),
};

const CONNECTION = {
  address: "https://api.example.test/api/v1/hooks/github/gh_abc",
  last4: "wxyz",
  repository: "example/app",
  verified_at: "2026-12-09T15:00:00Z",
  releases_to_knowledge: true,
  connected_at: "2026-12-09T14:59:00Z",
  repositories: [
    {
      name: "example/app",
      on: true,
      last_delivery_at: "2026-12-09T15:01:00Z",
      added: 1,
    },
    {
      name: "example/internal",
      on: false,
      last_delivery_at: "2026-12-09T15:00:00Z",
      added: 0,
    },
  ],
  deliveries: [
    {
      id: "d1",
      event: "release",
      repository: "example/app",
      result: "added",
      detail: "Added example/app v0.7.0 to Knowledge.",
      knowledge_id: "k1",
      received_at: "2026-12-09T15:01:00Z",
    },
  ],
};

const draw = (page: ReactNode, options: FakeHostOptions = {}) =>
  render(
    <WithHost host={fakeHost({ actions: { github: api }, ...options })}>
      {page}
    </WithHost>,
  );

beforeEach(() => {
  vi.resetAllMocks();
  api.read.mockResolvedValue(CONNECTION);
});
afterEach(cleanup);

describe("GitHub for one project", () => {
  it("has Triggers, draws the whole Account tab, and connects by its own dialog", () => {
    expect(ui.tabs?.map((t) => t.label)).toEqual(["Triggers"]);
    expect(ui.Account).toBe(Webhook);
    expect(ui.Connect).toBe(ConnectGithub);
  });

  it("shows the payload URL and the secret once, and says it connected only when closed", async () => {
    api.connect.mockResolvedValue({
      ...CONNECTION,
      secret: "s3cret-wxyz",
      problem: null,
    });
    const done = vi.fn();
    draw(<ConnectGithub open onOpenChange={vi.fn()} onConnected={done} />);
    await userEvent.click(screen.getByRole("button", { name: "Connect" }));
    expect(await screen.findByLabelText("Payload URL")).toHaveValue(
      CONNECTION.address,
    );
    expect(screen.getByLabelText("Secret")).toHaveValue("s3cret-wxyz");
    expect(
      screen.getByText("Copy both now. The secret is not shown again."),
    ).toBeVisible();
    expect(screen.getByText(/tick Releases only/)).toBeVisible();
    expect(done).not.toHaveBeenCalled();
    await userEvent.click(screen.getByRole("button", { name: "Done" }));
    expect(done).toHaveBeenCalledOnce();
  });

  it("lists each delivery and turns the release trigger off", async () => {
    api.switchReleases.mockResolvedValue({
      ...CONNECTION,
      releases_to_knowledge: false,
    });
    draw(<Triggers />);
    const row = await screen.findByRole("row", {
      name: /v0\.7\.0 to Knowledge/,
    });
    expect(within(row).getByText("added")).toBeVisible();
    const release = screen.getByRole("switch", {
      name: "Add each published release to Knowledge",
    });
    await userEvent.click(release);
    expect(api.switchReleases).toHaveBeenCalledWith(false);
    await waitFor(() => expect(release).not.toBeChecked());
  });

  it("shows the secret only by its last four, and a viewer cannot change anything", async () => {
    draw(<Webhook />, { canChange: false });
    expect(await screen.findByText("ending wxyz")).toBeVisible();
    expect(
      screen.queryByRole("button", { name: "Remove" }),
    ).not.toBeInTheDocument();
    expect(
      screen.getByRole("switch", {
        name: "Add releases from example/internal",
      }),
    ).toBeDisabled();
  });

  it("turns one repository on without touching the other", async () => {
    api.switchRepository.mockResolvedValue(CONNECTION);
    draw(<Webhook />);
    const add = "Add releases from example/";
    expect(
      await screen.findByRole("switch", { name: `${add}app` }),
    ).toBeChecked();
    await userEvent.click(
      screen.getByRole("switch", { name: `${add}internal` }),
    );
    expect(api.switchRepository.mock.calls).toEqual([
      ["example/internal", true],
    ]);
  });

  it("removes only after you confirm, then tells the console", async () => {
    const connectionChanged = vi.fn();
    draw(<Webhook />, { connectionChanged });
    await userEvent.click(
      await screen.findByRole("button", { name: "Remove" }),
    );
    expect(api.remove).not.toHaveBeenCalled();
    const ask = screen.getByRole("alertdialog", { name: "Remove GitHub?" });
    await userEvent.click(within(ask).getByRole("button", { name: "Remove" }));
    await waitFor(() => expect(connectionChanged).toHaveBeenCalledOnce());
  });
});
