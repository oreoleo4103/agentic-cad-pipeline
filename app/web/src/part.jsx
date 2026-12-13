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
  Action,
  projLink,
} from "./shared";
import { Tools } from "./tools";

// While a CAD run is going, out/ holds the newest attempt's renders (or the previous version before the
// first attempt has built). Say which, so an in-progress render isn't taken for the result.
function inProgress(job) {
  if (!active(job)) return null;
  const step = job.step || "",
    m = step.match(/(\d+)\/(\d+)/);
  if (!m) return "Previous version · new run in progress";
  const [i, max] = [Number(m[1]), Number(m[2])];
  if (step.startsWith("Reviewer"))
    return "Attempt " + i + "/" + max + " · being reviewed, not final";
  if (i > 1)
    return "Attempt " + (i - 1) + "/" + max + " · run still going, not final";
  return "Previous version · new run in progress";
}
export function Renders({ base, stamp, report, job }) {
  const note = inProgress(job);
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
      <div class={"renderframe" + (note && available ? " live" : "")}>
        {note && available && (
          <span class="livenote" role="status">
            <i /> {note}
          </span>
        )}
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
    // refetch at every step of a running job, so each attempt's renders show up as soon as they exist
    step = jobs.find((j) => j.project === p && j.part === n && active(j))?.step || "",
    state = useData(url, rev + "|" + step),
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
  const stamp = encodeURIComponent((m.updated || "") + "-" + rev + "-" + step),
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
        <Renders base={base} stamp={stamp} report={d.report} job={job} />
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
            <div>
              <label class="inline">
                <input name="rewrite" type="checkbox" />
                Rewrite spec
              </label>
            </div>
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
