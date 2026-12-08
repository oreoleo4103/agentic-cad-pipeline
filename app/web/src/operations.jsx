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
  partLink,
  usd,
} from "./shared";
export function Queue() {
  const { rev, refresh, notify } = useApp(),
    [group, set] = useState("filament"),
    [done, include] = useState(false);
  const state = useData(
    "/api/queue?group_by=" + group + "&include_done=" + done,
    rev,
  );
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
        <label class="inline">
          <input
            type="checkbox"
            checked={done}
            onChange={(e) => include(e.target.checked)}
          />
          Show printed
        </label>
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
                <p>Approve a part to add its STL to the print queue.</p>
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
                      {i.filament} · {i.copies} copies · {i.state}
                    </p>
                    <small>{i.path}</small>
                    <div class="row">
                      <a download href={"/files/" + i.path}>
                        Download STL
                      </a>
                      {i.state === "queued" && (
                        <Action
                          run={async () => {
                            const r = await api(
                              "/api/projects/" +
                                i.project +
                                "/parts/" +
                                i.part +
                                "/printed",
                              "POST",
                            );
                            refresh();
                            notify(r.path);
                          }}
                        >
                          Mark printed
                        </Action>
                      )}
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
                      .filter(
                        (i) => i.filament === f.name && i.state === "queued",
                      ).length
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
              OpenRouter key{" "}
              {health.data.has_api_key ? "configured" : "missing"}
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
            <h3>OpenRouter</h3>
            {s.openrouter_error ? (
              <p class="error">{s.openrouter_error}</p>
            ) : (
              <dl>
                {[
                  "usage_monthly",
                  "limit",
                  "limit_remaining",
                  "limit_reset",
                ].map((k) => (
                  <>
                    <dt>{k.replaceAll("_", " ")}</dt>
                    <dd>
                      {s.openrouter?.[k] == null
                        ? "—"
                        : k === "limit_reset"
                          ? s.openrouter[k]
                          : usd(s.openrouter[k])}
                    </dd>
                  </>
                ))}
              </dl>
            )}
          </>
        )}
      </section>
    </aside>
  );
}
export function Settings() {
  const { rev, refresh, notify } = useApp(),
    state = useData("/api/settings/models", rev);
  return (
    <>
      <Head title="Settings" />
      <div class="homegrid">
        <section>
          <div class="sectionline">
            <h2>Model roles</h2>
          </div>
          {state.data ? (
            Object.entries(state.data.roles).map(([role, cfg]) => (
              <details key={role} class="panel">
                <summary>
                  {state.data.definitions[role].label}
                  <small>{cfg.model || "Select model"}</small>
                </summary>
                <Form
                  label="Save role"
                  submit={async (v) => {
                    await api("/api/settings/models", "PUT", {
                      roles: roleValues(v),
                    });
                    refresh();
                    notify("Role saved");
                  }}
                >
                  <RoleFields role={role} cfg={cfg} />
                </Form>
              </details>
            ))
          ) : (
            <Feedback state={state} />
          )}
        </section>
        <Spend />
      </div>
    </>
  );
}
