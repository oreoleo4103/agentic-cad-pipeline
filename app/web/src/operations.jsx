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
                  " API key" +
                  (health.data.api_keys > 1 ? "s" : "") +
                  " · " +
                  health.data.profiles +
                  " profile" +
                  (health.data.profiles === 1 ? "" : "s")
                : "No API key: add one under API keys"}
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
            {["by_profile", "by_role", "by_model"].map((k) => (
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
                  {k.provider === "mistral" ? "Mistral" : "OpenRouter"} · {k.name}
                  {s.local.by_key?.[k.id] != null && (
                    <small> · {usd(s.local.by_key[k.id])} here</small>
                  )}
                </h3>
                {k.note ? (
                  <p class="muted">{k.note}</p>
                ) : k.error ? (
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
function ProviderSelect({ value, detect }) {
  return (
    <label>
      Provider
      <select name="provider">
        {detect && <option value="">Detect from the key</option>}
        <option value="openrouter" selected={value === "openrouter"}>
          OpenRouter
        </option>
        <option value="mistral" selected={value === "mistral"}>
          Mistral
        </option>
      </select>
    </label>
  );
}
function KeySelect({ keys, value, keep }) {
  return (
    <label>
      {keep ? "Key for all stages" : "API key"}
      <select name="key" required={!keep}>
        {keep && <option value="">Keep each stage's key</option>}
        {keys.map((k) => (
          <option value={k.id} selected={k.id === value}>
            {k.name} ({k.provider_label}) {k.masked}
          </option>
        ))}
      </select>
    </label>
  );
}
function ProfileCard({ x, data, keys }) {
  const { refresh, notify } = useApp(),
    url = "/api/settings/profiles/" + x.id,
    [editing, edit] = useState(false);
  return (
    <details class="panel">
      <summary>
        {x.name}
        {x.default && <Chip>default</Chip>}
        <small>keys {x.keys.join(", ")}</small>
      </summary>
      <div class="row">
        {!x.default && (
          <Action
            run={async () => {
              await api(url + "/default", "POST");
              refresh();
              notify(x.name + " is now the default profile");
            }}
          >
            Make default
          </Action>
        )}
        <button type="button" onClick={() => edit(true)}>
          Rename or set one key
        </button>
        <Action
          run={async () => {
            if (!confirm("Remove the profile " + x.name + "?")) return;
            await api(url, "DELETE");
            refresh();
            notify(x.name + " removed");
          }}
        >
          Remove
        </Action>
      </div>
      {editing && (
        <Dialog title={"Profile " + x.name} close={() => edit(false)}>
          <Form
            primary
            label="Save"
            submit={async (v) => {
              await api(url, "PATCH", { name: v.name, key: v.key || null });
              edit(false);
              refresh();
              notify("Profile saved");
            }}
          >
            <label>
              Name
              <input name="name" required defaultValue={x.name} />
            </label>
            <KeySelect keys={keys} keep />
            <small class="muted">
              Puts this key on every stage. A stage that switches provider
              gets that provider's default model.
            </small>
          </Form>
        </Dialog>
      )}
      <h3>Models</h3>
      <Form
        label="Save models"
        submit={async (v) => {
          await api(url, "PATCH", { roles: roleValues(v) });
          refresh();
          notify("Models for " + x.name + " saved");
        }}
      >
        {Object.keys(data.definitions).map((role) => (
          <RoleFields key={role} role={role} cfg={x.roles[role]} keys={keys} />
        ))}
      </Form>
    </details>
  );
}
function KeyRow({ k }) {
  const { refresh, notify } = useApp(),
    url = "/api/settings/keys/" + k.id,
    [editing, edit] = useState(false);
  return (
    <article class="keyrow">
      <div>
        <strong>{k.name}</strong> <Chip>{k.provider_label}</Chip>{" "}
        <small>{k.masked}</small>
        <br />
        <small class="muted">
          {k.used_by.length ? "Used by " + k.used_by.join(", ") : "Not used by a profile"}
        </small>
      </div>
      <div class="row">
        <button type="button" onClick={() => edit(true)}>
          Rename or replace
        </button>
        <Action
          disabled={k.used_by.length > 0}
          run={async () => {
            if (!confirm("Remove the key " + k.name + "?")) return;
            await api(url, "DELETE");
            refresh();
            notify(k.name + " removed");
          }}
        >
          Remove
        </Action>
      </div>
      {editing && (
        <Dialog title={"Key " + k.name} close={() => edit(false)}>
          <Form
            primary
            label="Save"
            submit={async (v) => {
              await api(url, "PATCH", {
                name: v.name,
                key: v.secret || null,
                provider: v.provider,
              });
              edit(false);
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
            <ProviderSelect value={k.provider} />
            <small class="muted">
              Switching the provider resets models of profiles on this key
              that belong to the other provider.
            </small>
          </Form>
        </Dialog>
      )}
    </article>
  );
}
export function Settings() {
  const { rev, refresh, notify } = useApp(),
    profiles = useData("/api/settings/profiles", rev),
    keys = useData("/api/settings/keys", rev);
  return (
    <>
      <Head title="Settings" />
      <div class="homegrid">
        <section>
          <div class="sectionline">
            <h2>Profiles</h2>
          </div>
          <p class="muted">
            A profile is a key and a model for every stage; stages can use
            different keys. Runs use the default profile unless you pick
            another one.
          </p>
          {profiles.data && keys.data ? (
            <>
              {profiles.data.profiles.map((x) => (
                <ProfileCard
                  key={x.id + rev}
                  x={x}
                  data={profiles.data}
                  keys={keys.data}
                />
              ))}
              {keys.data.length > 0 && (
                <details class="panel">
                  <summary>＋ Add a profile</summary>
                  <Form
                    primary
                    label="Add profile"
                    submit={async (v) => {
                      const x = await api("/api/settings/profiles", "POST", {
                        name: v.name,
                        key: v.key,
                      });
                      refresh();
                      notify(
                        "Added " + x.name + ". It starts with the default profile's models, or the provider's defaults for a key of another provider.",
                      );
                    }}
                  >
                    <label>
                      Name
                      <input name="name" required placeholder="e.g. Cheap tests" />
                    </label>
                    <KeySelect keys={keys.data} />
                  </Form>
                </details>
              )}
            </>
          ) : (
            <Feedback state={profiles.data ? keys : profiles} />
          )}
          <div class="sectionline">
            <h2>API keys</h2>
          </div>
          <section class="panel">
            {keys.data ? (
              keys.data.map((k) => <KeyRow key={k.id + rev} k={k} />)
            ) : (
              <Feedback state={keys} />
            )}
            <details>
              <summary>＋ Add a key</summary>
              <Form
                primary
                label="Add key"
                submit={async (v) => {
                  const k = await api("/api/settings/keys", "POST", {
                    name: v.name,
                    key: v.secret,
                    provider: v.provider || null,
                  });
                  refresh();
                  notify("Added " + k.provider_label + " key " + k.name);
                }}
              >
                <label>
                  Name
                  <input name="name" required placeholder="e.g. Personal" />
                </label>
                <label>
                  Key
                  <input
                    name="secret"
                    type="password"
                    required
                    autocomplete="off"
                    placeholder="sk-or-v1-… or a Mistral key"
                  />
                </label>
                <ProviderSelect detect />
              </Form>
            </details>
          </section>
        </section>
        <Spend />
      </div>
    </>
  );
}
