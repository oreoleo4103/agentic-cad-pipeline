import { useState } from "preact/hooks";
import {
  api,
  useApp,
  useData,
  Feedback,
  active,
  usd,
  Head,
  Chip,
  Form,
  Filaments,
  Dialog,
  JobPanel,
  RoleFields,
  roleValues,
  Action,
  projLink,
} from "./shared";
import { Tools } from "./tools";

export function Renders({ base, stamp, report }) {
  const [view, setView] = useState("iso");
  const labels = {
    iso: "Isometric",
    front: "Front",
    top: "Top",
    right: "Right",
  };
  const available = report?.ok;
  return (
    <section class="panel render-panel">
      <div class="row">
        <h2>Renders</h2>
        {report?.bbox?.size && <small>{report.bbox.size.join(" × ")} mm</small>}
      </div>
      <div class="renderframe">
        {available ? (
          <img
            key={view + stamp}
            src={base + "/out/render_" + view + ".png?v=" + stamp}
            alt={labels[view] + " render"}
            onError={(e) => {
              e.currentTarget.alt = labels[view] + " render unavailable";
            }}
          />
        ) : (
          <div class="blank">
            <span class="cross">⊹</span>
            <strong>Awaiting geometry</strong>
            <small>Run CAD to generate the first views.</small>
          </div>
        )}
      </div>
      <div class="segments">
        {Object.entries(labels).map(([v, label]) => (
          <button aria-pressed={v === view} onClick={() => setView(v)}>
            {label}
          </button>
        ))}
      </div>
    </section>
  );
}
function Review({ last, report }) {
  const print = report?.printability;
  return (
    <section class="panel">
      <div class="row">
        <h2>Review</h2>
        {last && <Chip>{last.verdict}</Chip>}
      </div>
      <p>{last?.summary || "No review yet."}</p>
      {last?.checks?.length > 0 && (
        <div class="scroll">
          <table>
            <thead>
              <tr>
                {["Check", "Expected", "Measured", "Result"].map((t) => (
                  <th>{t}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {last.checks.map((c) => (
                <tr>
                  {[
                    c.check,
                    c.expected,
                    c.measured,
                    c.ok ? "Pass" : "Fail",
                  ].map((v) => (
                    <td>{String(v ?? "—")}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {[...(last?.issues || []), ...(print?.flags || [])].map((issue) => (
        <p class="error">{String(issue)}</p>
      ))}
      {print && (
        <p>
          Bed contact {print.bed_contact_mm2} mm² · Overhang{" "}
          {print.overhang_mm2} mm²
        </p>
      )}
      {report?.ok === false && (
        <div class="error">
          {report.error}
          <pre>{report.traceback}</pre>
        </div>
      )}
    </section>
  );
}
export function Part({ p, n }) {
  const { rev, refresh, notify, jobs, track } = useApp();
  const url = "/api/projects/" + p + "/parts/" + n,
    state = useData(url, rev),
    [edit, setEdit] = useState(false);
  if (!state.data) return <Feedback state={state} />;
  const d = state.data,
    m = d.meta,
    matching = jobs.filter((j) => j.project === p && j.part === n);
  const job =
      matching.find(active) ||
      matching.find((j) => j.id === d.active_job?.id) ||
      d.active_job ||
      matching[0],
    busy = active(job);
  const stamp = encodeURIComponent((m.updated || "") + "-" + rev),
    base = d.files_base;
  async function act(action) {
    const res = await api(url + "/" + action, "POST");
    refresh();
    const msg = {
      approve: "Written to print output: " + res.path,
      printed:
        "Marked printed. The file stays in the output folder until you delete it.",
      unqueue: "Removed from queue",
    }[action];
    notify(
      msg + (res.git_error ? " · Commit failed: " + res.git_error : ""),
      !!res.git_error,
    );
  }
  return (
    <>
      <Head title={m.title || n} back={{ href: projLink(p), text: p }}>
        <Chip>{m.status}</Chip>
      </Head>
      <div class="partmeta">
        <span>{m.filament || "Filament unassigned"}</span>
        <span>
          {m.copies} {m.copies === 1 ? "copy" : "copies"}
        </span>
        <span>{m.orientation || "Orientation unset"}</span>
        <span>{m.iterations} iterations</span>
        <b>{usd(m.cost_usd)}</b>
        <button onClick={() => setEdit(true)}>Edit details</button>
      </div>
      {edit && (
        <Dialog title="Part details" close={() => setEdit(false)}>
          <Form
            label="Save details"
            submit={async (v) => {
              await api(url, "PATCH", { ...v, copies: Number(v.copies) });
              setEdit(false);
              refresh();
            }}
          >
            <label>
              Title
              <input name="title" required defaultValue={m.title} />
            </label>
            <Filaments value={m.filament} />
            <label>
              Copies
              <input
                name="copies"
                type="number"
                min="1"
                defaultValue={m.copies}
                required
              />
            </label>
            <label>
              Orientation
              <input name="orientation" defaultValue={m.orientation} />
            </label>
          </Form>
        </Dialog>
      )}
      <JobPanel job={job} />
      <div class="split">
        <Renders base={base} stamp={stamp} report={d.report} />
        <Review last={d.history.at(-1)} report={d.report} />
      </div>
      <div class="split">
        <section class="panel">
          <h2>CAD run</h2>
          <Form
            primary
            label="Run CAD"
            disabled={busy}
            submit={async (v) =>
              track(
                await api(url + "/run", "POST", {
                  instruction: v.instruction,
                  regenerate_spec: !!v.rewrite,
                  overrides: roleValues(v),
                }),
              )
            }
          >
            <label>
              Change request
              <textarea
                name="instruction"
                placeholder="Describe a change, or leave empty for the first run."
              />
            </label>
            <details>
              <summary>Run options</summary>
              <label class="inline">
                <input name="rewrite" type="checkbox" />
                Rewrite spec
              </label>
              {["spec", "coder", "reviewer"].map((role) => (
                <RoleFields role={role} optional />
              ))}
            </details>
          </Form>
        </section>
        <section class="panel">
          <h2>Print actions</h2>
          {m.status === "queued" ? (
            <div class="row">
              <Action run={() => act("printed")}>Mark printed</Action>
              <Action run={() => act("unqueue")}>Unqueue</Action>
            </div>
          ) : (
            <Action
              disabled={busy || !m.filament || !d.report?.ok}
              run={() => act("approve")}
            >
              Approve for print
            </Action>
          )}
          {!m.filament && <p>Set a filament before approval.</p>}
          {d.report?.ok && (
            <div class="row">
              {["stl", "step"].map((ext) => (
                <a download href={base + "/out/part." + ext}>
                  Download {ext.toUpperCase()}
                </a>
              ))}
            </div>
          )}
        </section>
      </div>
      <Tools d={d} url={url} busy={busy} stamp={stamp} />
    </>
  );
}
