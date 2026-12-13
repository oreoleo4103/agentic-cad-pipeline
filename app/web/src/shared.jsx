import { useEffect, useRef, useState } from "preact/hooks";
import { createContext } from "preact";
import { useContext } from "preact/hooks";

export const Context = createContext(null);
export const useApp = () => useContext(Context);
export const usd = (n) => "$" + Number(n || 0).toFixed(3);
export const active = (j) => j && ["queued", "running"].includes(j.status);
export const partLink = (p, n) =>
  "#/projects/" + encodeURIComponent(p) + "/parts/" + encodeURIComponent(n);
export const projLink = (p) => "#/projects/" + encodeURIComponent(p);
export const moneyDate = (t) => (t ? new Date(t).toLocaleString() : "—");
export async function request(url, method = "GET", body) {
  const multipart = body instanceof FormData;
  const res = await fetch(url, {
    method,
    headers: body && !multipart ? { "Content-Type": "application/json" } : {},
    body: multipart ? body : JSON.stringify(body),
  });
  if (!res.ok) {
    const detail = (await res.json().catch(() => ({}))).detail;
    throw Error(
      typeof detail === "string"
        ? detail
        : detail
          ? JSON.stringify(detail)
          : res.status + " " + res.statusText,
    );
  }
  return res;
}
export const api = async (...args) => (await request(...args)).json();
export function useData(url, revision = 0) {
  const [state, set] = useState({});
  useEffect(() => {
    let live = true;
    api(url).then(
      (data) => live && set({ url, data }),
      (e) => live && set({ url, error: e.message }),
    );
    return () => {
      live = false;
    };
  }, [url, revision]);
  return state.url === url ? state : {};
}
export function Feedback({ state }) {
  return state.error ? (
    <p class="error" role="alert">
      {state.error}
    </p>
  ) : (
    <p class="muted" role="status">
      Loading…
    </p>
  );
}
export function Action({ children, run, disabled, primary = false }) {
  const [busy, set] = useState(false),
    { notify } = useApp();
  return (
    <button
      type="button"
      class={primary ? "primary" : ""}
      disabled={disabled || busy}
      onClick={async () => {
        set(true);
        try {
          await run();
        } catch (e) {
          notify(e.message, true);
        } finally {
          set(false);
        }
      }}
    >
      {busy ? "Working…" : children}
    </button>
  );
}
export function Form({
  children,
  submit,
  label,
  disabled = false,
  primary = false,
  inline = false,
}) {
  const [busy, set] = useState(false),
    [error, fail] = useState("");
  return (
    <form
      class={inline ? "inlineform" : undefined}
      onSubmit={async (e) => {
        e.preventDefault();
        if (busy) return;
        const values = Object.fromEntries(new FormData(e.currentTarget));
        set(true);
        fail("");
        try {
          await submit(values);
        } catch (e) {
          fail(e.message);
        } finally {
          set(false);
        }
      }}
    >
      {children}
      {error && (
        <p class="error" role="alert">
          {error}
        </p>
      )}
      <button disabled={busy || disabled} class={primary ? "primary" : ""}>
        {busy ? "Working…" : label}
      </button>
    </form>
  );
}
export function Dialog({ title, close, children }) {
  const ref = useRef();
  useEffect(() => {
    const d = ref.current;
    d.showModal();
    return () => d.close();
  }, []);
  return (
    <dialog ref={ref} onCancel={close}>
      <header>
        <h2>{title}</h2>
        <button aria-label="Close dialog" onClick={close}>
          ×
        </button>
      </header>
      {children}
    </dialog>
  );
}
export function Slug({ label = "Name" }) {
  return (
    <label>
      {label}
      <input
        name="name"
        required
        maxLength={64}
        pattern="[a-z0-9][a-z0-9\-]{0,63}"
        placeholder="e.g. workshop-fixtures"
      />
      <small>Lowercase letters, digits and dashes</small>
    </label>
  );
}
export function Filaments({ value = "" }) {
  const { meta } = useApp();
  return (
    <label>
      Filament
      <select name="filament" aria-label="Filament">
        <option value="">Unassigned</option>
        {meta.filaments.map((f) => (
          <option key={f.name} selected={value === f.name}>
            {f.name}
          </option>
        ))}
      </select>
    </label>
  );
}
export const Chip = ({ children }) => <span class="chip">{children}</span>;
const ICONS = {
  check: <path d="M4 12.5l5 5L20 6.5" />,
  cross: <path d="M6 6l12 12M18 6L6 18" />,
  image: (
    <>
      <rect x="3.5" y="4.5" width="17" height="15" rx="2" />
      <circle cx="9" cy="10" r="1.8" />
      <path d="M4 17.5l5-5 4 4 2.5-2.5 5 4.5" />
    </>
  ),
};
export const Icon = ({ name }) => (
  <svg
    class={"icon icon-" + name}
    viewBox="0 0 24 24"
    aria-hidden="true"
    fill="none"
    stroke="currentColor"
    stroke-width={name === "image" ? 1.8 : 2.6}
    stroke-linecap="round"
    stroke-linejoin="round"
  >
    {ICONS[name]}
  </svg>
);
export function Head({ title, children, back }) {
  return (
    <div class="pagehead">
      {back && (
        <a class="crumb" href={back.href}>
          ‹ {back.text}
        </a>
      )}
      <div class="headingrow">
        <h1>{title}</h1>
        {children}
      </div>
    </div>
  );
}
export function Editor({ title, text, url }) {
  const { refresh, notify } = useApp();
  return (
    <details class="panel">
      <summary>{title}</summary>
      <Form
        label={"Save " + title.toLowerCase()}
        submit={async (v) => {
          await api(url, "PUT", v);
          refresh();
          notify(title + " saved");
        }}
      >
        <label>
          Markdown
          <textarea key={text} name="text" rows="12" defaultValue={text} />
        </label>
      </Form>
    </details>
  );
}
export function ModelField({ role, value, provider = "openrouter" }) {
  const [catalog, set] = useState([]),
    [error, fail] = useState(""),
    [busy, loading] = useState(false),
    [selected, select] = useState(value || ""),
    [list] = useState(() => "models-" + role + "-" + Math.random().toString(36).slice(2, 8)); // one per key form
  const model = catalog.find((m) => m.id === selected);
  async function load(refresh = false) {
    loading(true);
    fail("");
    try {
      set(
        await api(
          "/api/settings/available-models/" +
            role +
            "?provider=" +
            provider +
            (refresh ? "&refresh=true" : ""),
        ),
      );
    } catch (e) {
      fail(e.message);
    } finally {
      loading(false);
    }
  }
  return (
    <div class="modelfield">
      <label>
        Model
        <input
          name={role + ".model"}
          list={list}
          defaultValue={value || ""}
          placeholder="Search models"
          onInput={(e) => select(e.currentTarget.value)}
          onFocus={() => {
            if (!catalog.length && !busy && !error) load();
          }}
        />
      </label>
      <datalist id={list}>
        {catalog.map((m) => (
          <option value={m.id} key={m.id}>
            {m.name} · In {m.price_in_per_m ?? "—"} / Out{" "}
            {m.price_out_per_m ?? "—"} USD per 1M · {m.context ?? "—"} tokens
          </option>
        ))}
      </datalist>
      {model && (
        <p>
          <small>
            {model.name} · Input {model.price_in_per_m ?? "—"} / output{" "}
            {model.price_out_per_m ?? "—"} USD per 1M · {model.context ?? "—"}{" "}
            tokens
            {model.references != null &&
              (model.references
                ? " · takes up to " + model.references + " reference photos"
                : " · no reference photos")}
          </small>
        </p>
      )}
      <button type="button" disabled={busy} onClick={() => load(true)}>
        {busy ? "Loading models…" : "Refresh list"}
      </button>
      {error && <p class="error">{error}</p>}
    </div>
  );
}
export function RoleFields({ role, cfg, keys }) {
  const { meta } = useApp(),
    def = meta.roles[role],
    [keyId, setKey] = useState(cfg?.key),
    provider = keys?.find((k) => k.id === keyId)?.provider || cfg?.provider;
  return (
    <fieldset>
      <legend>{def.label}</legend>
      <small>
        {def.input.join(" + ")} input · {def.output} output
      </small>
      <div class="keymodel">
        <label>
          Key
          <select
            name={role + ".key"}
            onChange={(e) => setKey(e.currentTarget.value)}
          >
            {(keys || []).map((k) => (
              <option value={k.id} selected={k.id === keyId}>
                {k.name} ({k.provider_label})
              </option>
            ))}
          </select>
        </label>
        <ModelField
          key={provider}
          role={role}
          value={provider === cfg?.provider ? cfg?.model : ""}
          provider={provider}
        />
      </div>
      {provider === "mistral" && role === "concept_image" && (
        <p>
          <small class="muted">
            Mistral draws with its built-in image tool: pick the chat model
            that calls it. It can't take reference photos, so in a project with
            photos the image fails; use an OpenRouter key here for that.
          </small>
        </p>
      )}
      <div class="fields">
        {Object.keys(def.settings).map((k) => (
          <label key={k}>
            {k.replaceAll("_", " ")}
            {meta.setting_choices[k] ? (
              <select name={role + "." + k}>
                {meta.setting_choices[k].map((o) => (
                  <option selected={cfg?.[k] === o}>{o}</option>
                ))}
              </select>
            ) : (
              <input
                type="number"
                step={k === "temperature" ? "any" : 1}
                min={k === "temperature" || k === "top_n" ? 0 : 1}
                name={role + "." + k}
                defaultValue={cfg?.[k] ?? ""}
                required
              />
            )}
          </label>
        ))}
      </div>
    </fieldset>
  );
}
export function roleValues(values) {
  const roles = {};
  for (const [key, val] of Object.entries(values)) {
    if (!key.includes(".") || val === "") continue;
    const [role, k] = key.split(".");
    (roles[role] ??= {})[k] = ["key", "model", "reasoning_effort", "quality"].includes(
      k,
    )
      ? val
      : Number(val);
  }
  return roles;
}
// The profile every job uses (server-wide default, so all devices agree). Lives in the header.
export function HeaderProfile() {
  const { rev, refresh, notify } = useApp(),
    state = useData("/api/settings/profiles", rev),
    profiles = state.data?.profiles || [];
  useEffect(() => {
    // another device may have switched the profile: refetch when this tab comes back
    const back = () => document.visibilityState === "visible" && refresh();
    document.addEventListener("visibilitychange", back);
    return () => document.removeEventListener("visibilitychange", back);
  }, []);
  if (!profiles.length) return null;
  const current = profiles.find((x) => x.default);
  return (
    <label class="profilepick" title="Profile used for everything you start">
      <span>Profile</span>
      <select
        onChange={async (e) => {
          const id = e.currentTarget.value;
          try {
            await api("/api/settings/profiles/" + id + "/default", "POST");
            refresh();
          } catch (err) {
            notify(err.message, true);
          }
        }}
      >
        {profiles.map((x) => (
          <option value={x.id} selected={x.id === current?.id}>
            {x.name}
          </option>
        ))}
      </select>
    </label>
  );
}
export function JobPanel({ job }) {
  if (!job) return null;
  return (
    <section class="job panel">
      <div class="row">
        <h2>{job.kind.toUpperCase()} job</h2>
        <Chip>{job.status}</Chip>
        <b>{usd(job.cost_usd)}</b>
      </div>
      {job.step && <p>{job.step}</p>}
      {job.error && (
        <p class="error" role="alert">
          {job.error}
        </p>
      )}
      <details open={active(job)}>
        <summary>Job log ({job.log.length})</summary>
        <pre>
          {job.log.map((l) => l.t + "  " + l.msg).join("\n") ||
            "Waiting for first step."}
        </pre>
      </details>
      {active(job) && (
        <Action
          disabled={job.cancel_requested}
          run={() => api("/api/jobs/" + job.id + "/cancel", "POST")}
        >
          {job.cancel_requested ? "Cancellation requested" : "Cancel job"}
        </Action>
      )}
    </section>
  );
}
// Ctrl/Cmd+V anywhere on the page with an image on the clipboard calls onImage(file).
// Text pastes are left alone. Off while `enabled` is false.
export function usePasteImage(onImage, enabled = true) {
  const latest = useRef(onImage);
  latest.current = onImage;
  useEffect(() => {
    if (!enabled) return;
    function paste(e) {
      const item = [...(e.clipboardData?.items || [])].find(
        (x) => x.kind === "file" && x.type.startsWith("image/"),
      );
      const f = item?.getAsFile();
      if (!f) return;
      e.preventDefault();
      const ext = f.type.split("/")[1].replace("jpeg", "jpg");
      const stamp = new Date().toISOString().slice(0, 19).replace(/[-:]/g, "").replace("T", "-");
      latest.current(new File([f], "pasted-" + stamp + "." + ext, { type: f.type }));
    }
    document.addEventListener("paste", paste);
    return () => document.removeEventListener("paste", paste);
  }, [enabled]);
}
