import { useState, useEffect, useRef } from "preact/hooks";
import MarkdownIt from "markdown-it";
import { diffLines } from "diff";
import {
  api,
  request,
  useApp,
  Form,
  Editor,
  Action,
  usd,
  moneyDate,
  usePasteImage,
} from "./shared";
const markdown = new MarkdownIt({ html: false });
const snap = (base, n) => base + "/out/iter-" + String(n).padStart(3, "0");
function Compare({ base, history, stamp }) {
  const [a, pickA] = useState(history.at(-2).iteration),
    [b, pickB] = useState(history.at(-1).iteration),
    [pair, set] = useState(null),
    [error, fail] = useState("");
  useEffect(() => {
    let live = true;
    set(null);
    fail("");
    Promise.all(
      [a, b].map(async (n) => {
        const dir = snap(base, n);
        const [report, code] = await Promise.all([
          api(dir + "/report.json?v=" + stamp),
          request(dir + "/part.py?v=" + stamp).then((r) => r.text()),
        ]);
        return { dir, report, code };
      }),
    ).then(
      (data) => live && set(data),
      (e) => live && fail(e.message),
    );
    return () => {
      live = false;
    };
  }, [a, b, base, stamp]);
  return (
    <>
      <div class="split">
        {[
          [a, pickA],
          [b, pickB],
        ].map(([v, set], i) => (
          <div>
            <label>
              {i ? "After" : "Before"}
              <select value={v} onChange={(e) => set(Number(e.target.value))}>
                {history.map((h) => (
                  <option value={h.iteration}>Iteration {h.iteration}</option>
                ))}
              </select>
            </label>
            {pair && (
              <>
                {pair[i].report.ok && (
                  <img
                    class="concept"
                    alt="Isometric render"
                    src={pair[i].dir + "/render_iso.png?v=" + stamp}
                  />
                )}
                <pre>{JSON.stringify(pair[i].report, null, 2)}</pre>
              </>
            )}
          </div>
        ))}
      </div>
      {error && <p class="error">{error}</p>}
      {pair && (
        <>
          <h3>Script differences</h3>
          <pre>
            {diffLines(pair[0].code, pair[1].code).map((d) => (
              <span class={d.added ? "added" : d.removed ? "removed" : ""}>
                {d.value
                  .trimEnd()
                  .split("\n")
                  .map((l) => (d.added ? "+ " : d.removed ? "− " : "  ") + l)
                  .join("\n") + "\n"}
              </span>
            ))}
          </pre>
        </>
      )}
    </>
  );
}
function Viewer({ src }) {
  const ref = useRef(),
    controller = useRef(),
    [measuring, measure] = useState(false),
    [distance, setDistance] = useState(""),
    [error, fail] = useState(""),
    [loading, set] = useState(true);
  useEffect(() => {
    let stop = false,
      dispose;
    set(true);
    fail("");
    measure(false);
    setDistance("");
    import("./viewer")
      .then((m) => m.mount(ref.current, src, () => stop, setDistance))
      .then((handle) => {
        if (stop) handle?.dispose();
        else {
          controller.current = handle;
          dispose = handle?.dispose;
          set(false);
        }
      })
      .catch((e) => {
        if (!stop) {
          fail(e.message);
          set(false);
        }
      });
    return () => {
      stop = true;
      dispose?.();
    };
  }, [src]);
  return (
    <>
      {loading && <p>Loading mesh…</p>}
      {error && <p class="error">{error}</p>}
      <div class="viewer" ref={ref} />
      <div class="row">
        <small>Drag to orbit · Scroll to zoom · Bed at Z = 0 mm</small>
        {!loading && !error && (
          <button
            aria-pressed={measuring}
            onClick={() => {
              controller.current?.setMeasure(!measuring);
              measure(!measuring);
            }}
          >
            {measuring ? "End measurement" : "Measure distance"}
          </button>
        )}
      </div>
      {distance && <p role="status">{distance}</p>}
    </>
  );
}
export function Tools({ d, url, busy, stamp }) {
  const { refresh, notify, track } = useApp(),
    [compare, setCompare] = useState(false),
    [view, setView] = useState(false),
    [code, show] = useState(null),
    refInput = useRef(),
    [pasted, setPasted] = useState(null); // object URL of a pasted image waiting in the file field
  const base = d.files_base;
  usePasteImage((f) => {
    const dt = new DataTransfer();
    dt.items.add(f);
    refInput.current.files = dt.files;
    setPasted((old) => (old && URL.revokeObjectURL(old), URL.createObjectURL(f)));
  });
  useEffect(() => show(null), [stamp]);
  return (
    <>
      <section class="panel">
        <h2>References</h2>
        <div class="refs">
          {d.refs.map((name) => (
            <a
              href={base + "/refs/" + encodeURIComponent(name)}
              target="_blank"
              rel="noreferrer"
            >
              {/\.(png|jpe?g|webp)$/i.test(name) && (
                <img
                  class="thumb"
                  alt=""
                  src={
                    base + "/refs/" + encodeURIComponent(name) + "?v=" + stamp
                  }
                />
              )}{" "}
              {name}
            </a>
          ))}
        </div>
        <Form
          label="Upload reference"
          submit={async (v) => {
            const data = new FormData();
            data.append("file", v.file);
            await api(url + "/refs", "POST", data);
            setPasted(null);
            refresh();
            notify("Reference uploaded");
          }}
        >
          <label>
            Reference file
            <input
              ref={refInput}
              type="file"
              name="file"
              required
              accept=".png,.jpg,.jpeg,.webp,.step,.stp,.stl,.pdf,.md,.txt"
              onChange={() => setPasted(null)}
            />
            <small class="nocamera">Or paste an image (Ctrl+V).</small>
          </label>
          {pasted && <img class="pasted" src={pasted} alt="Pasted image" />}
        </Form>
      </section>
      <details class="panel">
        <summary>Specification</summary>
        <article
          class="markdown"
          dangerouslySetInnerHTML={{ __html: markdown.render(d.spec) }}
        />
        <Editor title="Spec" text={d.spec} url={url + "/spec"} />
      </details>
      <details class="panel">
        <summary>Parameters</summary>
        {d.params_error && <p class="error">{d.params_error}</p>}
        {d.params.length ? (
          <Form
            label="Rebuild"
            disabled={busy}
            submit={async (v) => {
              const changes = Object.fromEntries(
                d.params
                  .map((p) => [
                    p.name,
                    p.type === "bool"
                      ? v[p.name] === "true"
                      : p.type === "str"
                        ? v[p.name]
                        : Number(v[p.name]),
                  ])
                  .filter(
                    ([k, val]) =>
                      val !== d.params.find((p) => p.name === k).value,
                  ),
              );
              track(await api(url + "/params", "POST", { changes }));
            }}
          >
            <div class="scroll">
              <table>
                <thead>
                  <tr>
                    <th>Parameter</th>
                    <th>Value</th>
                    <th>Comment</th>
                  </tr>
                </thead>
                <tbody>
                  {d.params.map((p) => (
                    <tr key={JSON.stringify([p.name, p.value])}>
                      <td>{p.name}</td>
                      <td>
                        {p.type === "bool" ? (
                          <select aria-label={p.name} name={p.name}>
                            <option selected={p.value}>true</option>
                            <option selected={!p.value}>false</option>
                          </select>
                        ) : (
                          <input
                            aria-label={p.name}
                            name={p.name}
                            defaultValue={p.value}
                            type={p.type === "str" ? "text" : "number"}
                            step={p.type === "int" ? 1 : "any"}
                            required={p.type !== "str"}
                          />
                        )}
                      </td>
                      <td>{p.comment}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </Form>
        ) : (
          <p>No editable parameters.</p>
        )}
      </details>
      <details class="panel">
        <summary>Iterations ({d.history.length})</summary>
        {!d.history.length && <p>No snapshots yet.</p>}
        {d.history.length > 1 && (
          <button onClick={() => setCompare(!compare)}>
            {compare ? "Close comparison" : "Compare iterations"}
          </button>
        )}
        {compare && d.history.length > 1 && (
          <Compare history={d.history} base={base} stamp={stamp} />
        )}{" "}
        {d.history
          .slice()
          .reverse()
          .map((h) => (
            <article class="iteration">
              {h.verdict !== "error" && (
                <img
                  class="thumb"
                  alt={"Iteration " + h.iteration}
                  src={snap(base, h.iteration) + "/render_iso.png?v=" + stamp}
                />
              )}
              <div>
                <h3>
                  Iteration {h.iteration} · {h.verdict}
                </h3>
                <small>
                  {moneyDate(h.t)} · {usd(h.cost_usd)}
                </small>
                <p>{h.summary}</p>
                <p>
                  {Object.entries(h.models || {})
                    .map(([r, m]) => r + " " + m)
                    .join(" · ")}
                </p>
                {h.note && <p>{h.note}</p>}
                <Action
                  disabled={busy}
                  run={async () =>
                    track(await api(url + "/rollback/" + h.iteration, "POST"))
                  }
                >
                  Roll back to {h.iteration}
                </Action>
              </div>
            </article>
          ))}
      </details>
      <details class="panel" onToggle={(e) => setView(e.currentTarget.open)}>
        <summary>3D viewer</summary>
        {view &&
          (d.report?.ok ? (
            <Viewer src={base + "/out/part.stl?v=" + stamp} />
          ) : (
            <p>Run CAD to generate the mesh.</p>
          ))}
      </details>
      <details class="panel">
        <summary>Part script</summary>
        {d.has_script ? (
          <>
            <Action run={async () => show((await api(url + "/script")).code)}>
              View script
            </Action>
            {code != null && <pre>{code}</pre>}
          </>
        ) : (
          <p>No script yet.</p>
        )}
      </details>
    </>
  );
}
