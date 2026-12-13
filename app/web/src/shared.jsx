import { useEffect, useRef, useState } from "preact/hooks";
import { createContext } from "preact";
import { useContext } from "preact/hooks";
import MarkdownIt from "markdown-it";

const markdown = new MarkdownIt({ html: false });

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
// A text document (project context, part spec): read formatted, edit as plain fields.
// Each "## " section becomes one labelled field; the template's <!-- hints --> are shown as help and kept in
// the file. "Whole text" edits everything at once (tables, new sections).
const COMMENT = /<!--([\s\S]*?)-->/g;
export function splitDoc(text) {
  const lines = (text || "").split("\n"),
    pre = [],
    sections = [];
  for (const line of lines) {
    const m = line.match(/^## (.*)$/);
    if (m) sections.push({ title: m[1].trim(), raw: [] });
    else (sections.at(-1)?.raw || pre).push(line);
  }
  for (const x of sections) {
    const raw = x.raw.join("\n");
    x.hints = [...raw.matchAll(COMMENT)].map((m) =>
      m[1].replace(/\s+/g, " ").trim(),
    );
    x.body = raw.replace(COMMENT, "").replace(/^\n+|\s+$/g, "");
    x.table = parseTable(x.body); // a section that is just a table is edited as a grid
    delete x.raw;
  }
  // before the first section: an optional "# Title" line, hints (kept, not shown) and an intro
  let head = pre.join("\n");
  const preHints = [...head.matchAll(COMMENT)].map((m) => m[0]);
  head = head.replace(COMMENT, "");
  const t = head.match(/^\s*# (.*)$/m);
  if (t) head = head.replace(t[0], "");
  return {
    title: t ? t[1].trim() : null,
    preHints,
    intro: head.trim(),
    sections,
  };
}
const cells = (line) =>
  line
    .trim()
    .replace(/^\||\|$/g, "")
    .split("|")
    .map((c) => c.trim());
function parseTable(body) {
  const lines = body.split("\n").filter((l) => l.trim());
  if (lines.length < 2 || !lines.every((l) => l.trim().startsWith("|")))
    return null;
  if (!/^[\s|:-]+$/.test(lines[1])) return null;
  const head = cells(lines[0]);
  return {
    head,
    rows: lines.slice(2).map((l) => head.map((_, i) => cells(l)[i] ?? "")),
  };
}
function tableText({ head, rows }) {
  const line = (r) =>
    "| " + r.map((c) => c.replace(/\|/g, "/").trim()).join(" | ") + " |";
  return [
    line(head),
    "|" + head.map(() => "---").join("|") + "|",
    ...rows.filter((r) => r.some((c) => c.trim())).map(line),
  ].join("\n");
}
function TableField({ table, onChange }) {
  // onChange takes an updater (t => new t), so quick successive edits never work on a stale table
  const set = (r, c, v) =>
    onChange((t) => ({
      ...t,
      rows: t.rows.map((row, i) =>
        i === r ? row.map((x, j) => (j === c ? v : x)) : row,
      ),
    }));
  return (
    <div class="tablefield">
      <table>
        <thead>
          <tr>
            {table.head.map((h) => (
              <th>{h}</th>
            ))}
            <th />
          </tr>
        </thead>
        <tbody>
          {table.rows.map((row, r) => (
            <tr key={r}>
              {row.map((v, c) => (
                <td>
                  <input
                    value={v}
                    aria-label={table.head[c] + " row " + (r + 1)}
                    onInput={(e) => set(r, c, e.target.value)}
                  />
                </td>
              ))}
              <td>
                <button
                  type="button"
                  class="quiet"
                  aria-label={"Remove row " + (r + 1)}
                  onClick={() =>
                    onChange((t) => ({
                      ...t,
                      rows: t.rows.filter((_, i) => i !== r),
                    }))
                  }
                >
                  ✕
                </button>
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <button
        type="button"
        onClick={() =>
          onChange((t) => ({
            ...t,
            rows: [...t.rows, t.head.map(() => "")],
          }))
        }
      >
        ＋ Row
      </button>
    </div>
  );
}
export function joinDoc({ title, preHints, intro, sections }) {
  const pre = [
    title !== null ? "# " + title : "",
    preHints.join("\n"),
    intro.trim(),
  ]
    .filter((x) => x)
    .join("\n\n");
  const parts = sections.map(
    (x) =>
      "## " +
      x.title +
      "\n" +
      x.hints.map((h) => "<!-- " + h + " -->\n").join("") +
      (x.table
        ? tableText(x.table) + "\n"
        : x.body.trim()
          ? x.body.replace(/\s+$/, "") + "\n"
          : ""),
  );
  return (
    [pre, ...parts]
      .filter((x) => x !== "")
      .join("\n\n")
      .replace(/\n{3,}/g, "\n\n") + "\n"
  );
}
function Grow(props) {
  const ref = useRef();
  const fit = () => {
    const t = ref.current;
    if (!t) return;
    t.style.height = "auto";
    t.style.height = t.scrollHeight + 2 + "px";
  };
  useEffect(fit, []);
  return (
    <textarea
      ref={ref}
      rows="2"
      {...props}
      onInput={(e) => {
        fit();
        props.onInput?.(e);
      }}
    />
  );
}
// one document section: a label around a single field, a group around a table grid
const Field = ({ grid, children }) =>
  grid ? (
    <div class="gridfield" role="group">
      {children}
    </div>
  ) : (
    <label>{children}</label>
  );
export function TextDoc({ title, text, url, empty = "Nothing written yet." }) {
  const { refresh, notify } = useApp(),
    [doc, setDoc] = useState(null), // {pre, sections} while editing
    [whole, setWhole] = useState(null), // the full text while editing it as one field
    [busy, setBusy] = useState(false),
    [orig, setOrig] = useState(""), // text at the start of editing, to spot unsaved changes
    [error, fail] = useState("");
  const shown = (text || "").replace(COMMENT, "").replace(/^\s+$/, ""),
    editing = doc || whole !== null;
  const current = () => (whole !== null ? whole : joinDoc(doc));
  function start() {
    const d = splitDoc(text);
    if (d.sections.length) {
      setDoc(d);
      setOrig(joinDoc(d));
    } else {
      setWhole(text || "");
      setOrig(text || "");
    }
    fail("");
  }
  function stop() {
    if (current() !== orig && !confirm("Discard your changes?")) return;
    setDoc(null);
    setWhole(null);
  }
  async function save() {
    setBusy(true);
    fail("");
    try {
      await api(url, "PUT", { text: current() });
      setDoc(null);
      setWhole(null);
      refresh();
      notify(title + " saved");
    } catch (e) {
      fail(e.message);
    } finally {
      setBusy(false);
    }
  }
  const keys = (e) => {
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) {
      e.preventDefault();
      save();
    } else if (e.key === "Escape") stop();
  };
  if (!editing)
    return (
      <div class="textdoc">
        <div class="row">
          <button type="button" onClick={start}>
            Edit {title.toLowerCase()}
          </button>
        </div>
        {shown.trim() ? (
          <article
            class="markdown"
            dangerouslySetInnerHTML={{ __html: markdown.render(shown) }}
          />
        ) : (
          <p class="muted">{empty}</p>
        )}
      </div>
    );
  return (
    <div class="textdoc editing" onKeyDown={keys}>
      {whole !== null ? (
        <label>
          Whole text
          <Grow value={whole} onInput={(e) => setWhole(e.target.value)} />
          <small>
            Lines starting with "## " are the sections; text between &lt;!-- and
            --&gt; is a hint.
          </small>
        </label>
      ) : (
        <>
          {doc.title !== null && (
            <label>
              Title
              <input
                value={doc.title}
                onInput={(e) => {
                  const v = e.target.value;
                  setDoc((d) => ({ ...d, title: v }));
                }}
              />
            </label>
          )}
          {doc.intro && (
            <label>
              Intro
              <Grow
                value={doc.intro}
                onInput={(e) => {
                  const v = e.target.value;
                  setDoc((d) => ({ ...d, intro: v }));
                }}
              />
            </label>
          )}
          {doc.sections.map((x, i) => (
            <Field key={i} grid={!!x.table}>
              {x.title}
              {x.hints.length > 0 && <small>{x.hints.join(" ")}</small>}
              {x.table ? (
                <TableField
                  table={x.table}
                  onChange={(t) =>
                    setDoc((d) => {
                      const sections = [...d.sections];
                      sections[i] = { ...sections[i], table: t(sections[i].table) };
                      return { ...d, sections };
                    })
                  }
                />
              ) : (
                <Grow
                  value={x.body}
                  onInput={(e) => {
                    const v = e.target.value;
                    setDoc((d) => {
                      const sections = [...d.sections];
                      sections[i] = { ...sections[i], body: v };
                      return { ...d, sections };
                    });
                  }}
                />
              )}
            </Field>
          ))}
        </>
      )}
      {error && (
        <p class="error" role="alert">
          {error}
        </p>
      )}
      <div class="row">
        <button class="primary" type="button" disabled={busy} onClick={save}>
          {busy ? "Saving…" : "Save"}
        </button>
        <button type="button" disabled={busy} onClick={stop}>
          Cancel
        </button>
        {doc && (
          <button
            type="button"
            class="quiet"
            disabled={busy}
            onClick={() => {
              setWhole(joinDoc(doc));
              setDoc(null);
            }}
          >
            Whole text
          </button>
        )}
        <small class="muted nocamera">Ctrl+Enter saves · Esc cancels</small>
      </div>
    </div>
  );
}
export function ModelField({ role, value, provider = "openrouter" }) {
  const [catalog, set] = useState([]),
    [error, fail] = useState(""),
    [busy, loading] = useState(false),
    [selected, select] = useState(value || ""),
    [list] = useState(
      () => "models-" + role + "-" + Math.random().toString(36).slice(2, 8),
    ); // one per key form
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
            Mistral draws with its built-in image tool: pick the chat model that
            calls it. It can't take reference photos, so in a project with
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
    (roles[role] ??= {})[k] = [
      "key",
      "model",
      "reasoning_effort",
      "quality",
    ].includes(k)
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
      const stamp = new Date()
        .toISOString()
        .slice(0, 19)
        .replace(/[-:]/g, "")
        .replace("T", "-");
      latest.current(
        new File([f], "pasted-" + stamp + "." + ext, { type: f.type }),
      );
    }
    document.addEventListener("paste", paste);
    return () => document.removeEventListener("paste", paste);
  }, [enabled]);
}
