import { useState } from "preact/hooks";
import {
  api,
  useApp,
  useData,
  Feedback,
  Head,
  Chip,
  Form,
  Action,
  RoleFields,
  roleValues,
  Dialog,
  partLink,
  usd,
} from "./shared";
export function Queue() {
  const { rev, refresh, notify } = useApp(),
    [group, set] = useState("filament");
  const state = useData("/api/queue?group_by=" + group, rev);
  return (
    <>
      <Head title="Print queue" />
      <div class="filterbar">
        <div class="segments">
          {["filament", "project"].map((k) => (
            <button aria-pressed={group === k} onClick={() => set(k)}>
              By {k}
            </button>
          ))}
        </div>
      </div>
      {!state.data ? (
        <Feedback state={state} />
      ) : (
        <div class="homegrid">
          <section>
            <div class="sectionline">
              <h2>Print files</h2>
              <small>
                {state.data.groups.reduce((n, g) => n + g.items.length, 0)}{" "}
                items
              </small>
            </div>
            {state.data.groups.length === 0 && (
              <div class="empty">
                <h3>Queue is empty</h3>
                <p>
                  Approve a part to write its STL to the print output folder.
                  Files you delete there drop out of this list.
                </p>
              </div>
            )}
            {state.data.groups.map((g) => (
              <section class="panel">
                <h3>
                  {g.key} <Chip>{g.items.length}</Chip>
                </h3>
                {g.items.map((i) => (
                  <article class="queueitem">
                    <a href={partLink(i.project, i.part)}>
                      {i.project} / {i.part}
                    </a>
                    <p>
                      {i.filament} · {i.copies}{" "}
                      {i.copies === 1 ? "copy" : "copies"}
                    </p>
                    <small>{i.path}</small>
                    <div class="row">
                      <a download href={"/print-out/" + i.path}>
                        Download STL
                      </a>
                      <Action
                        run={async () => {
                          await api(
                            "/api/projects/" +
                              i.project +
                              "/parts/" +
                              i.part +
                              "/printed",
                            "POST",
                          );
                          refresh();
                          notify(
                            i.project +
                              "/" +
                              i.part +
                              " marked printed. The file stays in the output folder until you delete it.",
                          );
                        }}
                      >
                        Mark printed
                      </Action>
                    </div>
                  </article>
                ))}
              </section>
            ))}
          </section>
          <aside class="panel">
            <h2>Filaments</h2>
            {state.data.filaments.map((f) => (
              <p>
                <strong>{f.name}</strong>{" "}
                <Chip>
                  {
                    state.data.groups
                      .flatMap((g) => g.items)
                      .filter((i) => i.filament === f.name).length
                  }{" "}
                  queued
                </Chip>
                <br />
                <small>{f.notes}</small>
              </p>
            ))}
          </aside>
        </div>
      )}
    </>
  );
}
function Spend() {
  const { rev } = useApp(),
    spend = useData("/api/spend", rev),
    health = useData("/api/health", rev);
  const s = spend.data;
  return (
    <aside>
      <section class="panel">
        <h2>Server health</h2>
        {health.data ? (
          <>
            <Chip>{health.data.ok ? "Online" : "Unavailable"}</Chip>
            <p>
              {health.data.api_keys
                ? health.data.api_keys +
                  " OpenRouter key" +
                  (health.data.api_keys > 1 ? "s" : "")
                : "No OpenRouter key: add one under API keys"}
            </p>
          </>
        ) : (
          <Feedback state={health} />
        )}
      </section>
      <section class="panel">
        <h2>Monthly spend</h2>
        {!s ? (
          <Feedback state={spend} />
        ) : (
          <>
            <strong class="big">{usd(s.local.total_usd)}</strong>
            <small>
              {s.local.month} · {s.local.calls} calls
            </small>
            {["by_role", "by_model"].map((k) => (
              <details>
                <summary>{k.replace("_", " ")}</summary>
                {Object.entries(s.local[k]).length ? (
                  Object.entries(s.local[k]).map(([n, v]) => (
                    <p>
                      {n} · {usd(v)}
                    </p>
                  ))
                ) : (
                  <p>No calls this month.</p>
                )}
              </details>
            ))}
            {s.keys.map((k) => (
              <>
                <h3>
                  OpenRouter · {k.name}
                  {s.local.by_key?.[k.id] != null && (
                    <small> · {usd(s.local.by_key[k.id])} here</small>
                  )}
                </h3>
                {k.error ? (
                  <p class="error">{k.error}</p>
                ) : (
                  <dl>
                    {[
                      "usage_monthly",
                      "limit",
                      "limit_remaining",
                      "limit_reset",
                    ].map((f) => (
                      <>
                        <dt>{f.replaceAll("_", " ")}</dt>
                        <dd>
                          {k.openrouter?.[f] == null
                            ? "—"
                            : f === "limit_reset"
                              ? k.openrouter[f]
                              : usd(k.openrouter[f])}
                        </dd>
                      </>
                    ))}
                  </dl>
                )}
              </>
            ))}
          </>
        )}
      </section>
    </aside>
  );
}
function KeyCard({ k, data }) {
  const { refresh, notify } = useApp(),
    url = "/api/settings/keys/" + k.id,
    [renaming, rename] = useState(false);
  return (
    <details class="panel keycard">
      <summary>
        {k.name}
        {k.default && <Chip>default</Chip>}
        <small>{k.masked}</small>
      </summary>
      <div class="row">
        {!k.default && (
          <Action
            run={async () => {
              await api(url + "/default", "POST");
              refresh();
              notify(k.name + " is now the default");
            }}
          >
            Make default
          </Action>
        )}
        <button type="button" onClick={() => rename(true)}>
          Rename or replace key
        </button>
        <Action
          run={async () => {
            if (!confirm("Remove the key " + k.name + " and its models?")) return;
            await api(url, "DELETE");
            refresh();
            notify(k.name + " removed");
          }}
        >
          Remove
        </Action>
      </div>
      {renaming && (
        <Dialog title={"Key " + k.name} close={() => rename(false)}>
          <Form
            primary
            label="Save"
            submit={async (v) => {
              await api(url, "PATCH", { name: v.name, key: v.secret || null });
              rename(false);
              refresh();
              notify("Key saved");
            }}
          >
            <label>
              Name
              <input name="name" required defaultValue={k.name} />
            </label>
            <label>
              New key
              <input
                name="secret"
                type="password"
                autocomplete="off"
                placeholder={"Leave empty to keep " + k.masked}
              />
            </label>
          </Form>
        </Dialog>
      )}
      <h3>Models for this key</h3>
      <Form
        label="Save models"
        submit={async (v) => {
          await api(url, "PATCH", { roles: roleValues(v) });
          refresh();
          notify("Models for " + k.name + " saved");
        }}
      >
        {Object.keys(data.definitions).map((role) => (
          <RoleFields key={role} role={role} cfg={k.roles[role]} />
        ))}
      </Form>
    </details>
  );
}
export function Settings() {
  const { rev, refresh, notify } = useApp(),
    state = useData("/api/settings/keys", rev);
  return (
    <>
      <Head title="Settings" />
      <div class="homegrid">
        <section>
          <div class="sectionline">
            <h2>API keys</h2>
          </div>
          <p class="muted">
            Each OpenRouter key has its own model for every stage. Runs use the
            default key unless you pick another one.
          </p>
          {state.data ? (
            state.data.keys.map((k) => (
              <KeyCard key={k.id + rev} k={k} data={state.data} />
            ))
          ) : (
            <Feedback state={state} />
          )}
          <details class="panel">
            <summary>＋ Add a key</summary>
            <Form
              primary
              label="Add key"
              submit={async (v) => {
                const k = await api("/api/settings/keys", "POST", {
                  name: v.name,
                  key: v.secret,
                });
                refresh();
                notify("Added " + k.name + ". It starts with the default key's models.");
              }}
            >
              <label>
                Name
                <input name="name" required placeholder="e.g. Cheap tests" />
              </label>
              <label>
                OpenRouter key
                <input
                  name="secret"
                  type="password"
                  required
                  autocomplete="off"
                  placeholder="sk-or-v1-…"
                />
              </label>
            </Form>
          </details>
        </section>
        <Spend />
      </div>
    </>
  );
}
