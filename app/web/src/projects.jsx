import { useState } from "preact/hooks";
import {
  useApp,
  useData,
  Feedback,
  Head,
  Form,
  Dialog,
  Slug,
  api,
  partLink,
  projLink,
  Filaments,
  Chip,
  usd,
  Editor,
  Action,
  ProfilePick,
  JobPanel,
  active,
  Icon,
} from "./shared";
import { Photos } from "./photos";
function Bed({ volume }) {
  // Parallel projection of the configured printer envelope, in millimetres.
  const [x, y, z] = volume,
    s = 200 / Math.max(x, y, z),
    point = (a, b, c) =>
      [240 + (a - b) * s * 0.84, 160 + (a + b) * s * 0.38 - c * s * 0.73].join(
        ",",
      );
  const line = (a, b, cls = "") => (
    <line
      class={cls}
      x1={a.split(",")[0]}
      y1={a.split(",")[1]}
      x2={b.split(",")[0]}
      y2={b.split(",")[1]}
    />
  );
  return (
    <svg
      class="bed"
      viewBox="0 0 480 340"
      role="img"
      aria-label={
        "Printer build envelope, " + volume.join(" by ") + " millimetres"
      }
    >
      {Array.from({ length: 13 }, (_, i) => (
        <g>
          {line(point((x * i) / 12, 0, 0), point((x * i) / 12, y, 0))}
          {line(point(0, (y * i) / 12, 0), point(x, (y * i) / 12, 0))}
        </g>
      ))}
      {[
        [0, 0],
        [x, 0],
        [x, y],
        [0, y],
      ].map(([a, b], i, pts) => {
        const [u, v] = pts[(i + 1) % 4];
        return (
          <g>
            {line(point(a, b, 0), point(a, b, z), "guide")}
            {line(point(a, b, z), point(u, v, z), "edge")}
            {line(point(a, b, 0), point(u, v, 0), "edge")}
          </g>
        );
      })}
      <circle cx="240" cy="160" r="4" fill="var(--red)" />
    </svg>
  );
}
export function Projects() {
  const { rev, meta, refresh } = useApp(),
    state = useData("/api/projects", rev),
    [create, show] = useState(false);
  if (!state.data) return <Feedback state={state} />;
  const list = state.data,
    printer = meta.printer;
  return (
    <>
      <Head title="Projects">
        <button class="primary" onClick={() => show(true)}>
          ＋ New project
        </button>
      </Head>
      <div class="metrics">
        {[
          ["Projects", list.length],
          ["Parts", list.reduce((s, p) => s + p.parts, 0)],
          ["New ideas", list.reduce((s, p) => s + p.ideas_new, 0)],
        ].map(([label, n]) => (
          <div>
            <strong>{String(n).padStart(2, "0")}</strong>
            <small>{label}</small>
          </div>
        ))}
      </div>
      <div class="homegrid">
        <section>
          <div class="sectionline">
            <h2>Project index</h2>
          </div>
          {!list.length ? (
            <div class="empty">
              <i class="folder" />
              <h3>No projects yet</h3>
              <p>
                Create a project to collect parts, ideas and design context.
              </p>
            </div>
          ) : (
            list.map((p) => (
              <a class="indexrow" href={projLink(p.slug)}>
                <i class="folder" />
                <div>
                  <h3>{p.slug}</h3>
                  <small>
                    {p.parts} parts · {p.ideas_new} new ideas
                  </small>
                  <div>
                    {Object.entries(p.status_counts).map(([k, v]) => (
                      <Chip>
                        {k} {v}
                      </Chip>
                    ))}
                  </div>
                </div>
              </a>
            ))
          )}
        </section>
        <aside class="machine">
          <div class="sectionline">
            <h2>Printer profile</h2>
            <span class="led" />
          </div>
          <Bed volume={printer.build_volume_mm} />
          <h3>{printer.name}</h3>
          <dl>
            <dt>Build volume</dt>
            <dd>{printer.build_volume_mm.join(" × ")} mm</dd>
            <dt>Nozzle</dt>
            <dd>{printer.nozzle_mm} mm</dd>
          </dl>
        </aside>
      </div>
      {create && (
        <Dialog title="New project" close={() => show(false)}>
          <Form
            label="Create project"
            primary
            submit={async (v) => {
              const p = await api("/api/projects", "POST", v);
              refresh();
              location.hash = projLink(p.slug);
            }}
          >
            <Slug label="Project name" />
          </Form>
        </Dialog>
      )}
    </>
  );
}
// An idea I write down myself, e.g. sparked by a generated one. Stored as an idea card, not in the context.
function IdeaDialog({ root, idea, close, done, profile }) {
  const { track, refresh, notify } = useApp(),
    editing = !!idea;
  return (
    <Dialog title={editing ? "Edit idea" : "Note an idea"} close={close}>
      <Form
        primary
        label={editing ? "Save" : "Save idea"}
        submit={async (v) => {
          if (editing) {
            await api(root + "/" + idea.id, "PATCH", {
              title: v.title,
              summary: v.summary,
            });
            notify("Idea saved");
          } else {
            const r = await api(root, "POST", {
              title: v.title,
              summary: v.summary,
              generate_image: v.generate_image === "on",
              profile,
            });
            if (r.job) track(r.job);
            notify(r.job ? "Idea saved, generating image" : "Idea saved");
          }
          refresh();
          done?.();
          close();
        }}
      >
        <label>
          Title
          <input
            name="title"
            required
            maxLength={200}
            defaultValue={idea?.title}
            placeholder="e.g. Cable comb that clips onto the desk leg"
          />
        </label>
        <label>
          {editing && idea.source !== "manual" ? "Summary" : "Notes (optional)"}
          <textarea
            name="summary"
            rows="5"
            maxLength={4000}
            defaultValue={idea?.summary}
            placeholder="What it does, where it goes, what makes it different"
          />
          <small>
            The concept image is drawn from an image brief written from this.
          </small>
        </label>
        {!editing && (
          <label class="inline">
            <input type="checkbox" name="generate_image" />
            Generate a concept image
          </label>
        )}
      </Form>
    </Dialog>
  );
}
// One profile for everything started on the Ideas page: generating ideas, briefs and images.
function ProfileBar({ value, onChange }) {
  const { rev } = useApp(),
    state = useData("/api/settings/profiles", rev);
  if ((state.data?.profiles || []).length < 2) return null;
  return (
    <section class="panel profilebar">
      <ProfilePick
        roles={["brainstorm", "idea_filter", "image_brief", "concept_image"]}
        value={value}
        onChange={onChange}
      />
      <small class="muted">
        Used for everything you start on this page: generating ideas, image
        briefs and images.
      </small>
    </section>
  );
}
// The prompt the image model got (written by the Image brief stage). Editable; regenerating reuses it.
function ImageBrief({ root, i }) {
  const { refresh, notify } = useApp();
  return (
    <details class="brief">
      <summary>Image brief</summary>
      {i.status === "new" ? (
        <Form
          label="Save brief"
          submit={async (v) => {
            await api(root + "/" + i.id, "PATCH", { image_brief: v.image_brief });
            refresh();
            notify(
              v.image_brief.trim()
                ? "Brief saved. Regenerate the image to use it."
                : "Brief cleared. The next image gets a new one.",
            );
          }}
        >
          <textarea
            name="image_brief"
            rows="6"
            maxLength={4000}
            defaultValue={i.image_brief || ""}
            placeholder="Written before the next image. Or write your own: what the image model should draw."
          />
        </Form>
      ) : (
        <p>{i.image_brief}</p>
      )}
    </details>
  );
}
function Ideas({ p, project }) {
  const { rev, track, jobs, refresh } = useApp(),
    root = "/api/projects/" + p + "/ideas",
    state = useData(root, rev),
    [filter, set] = useState("new"),
    [dialog, openDialog] = useState(null), // {idea?}
    [profile, setProfile] = useState(null); // for every job started on this page; null = default
  const latest = jobs.filter((j) => j.project === p && !j.part),
    job = latest.find(active) || latest[0];
  return (
    <>
      <ProfileBar value={profile} onChange={setProfile} />
      <section class="panel">
        <h2>Generate ideas</h2>
        <Form
          primary
          label="Generate ideas"
          disabled={active(job)}
          submit={async (v) =>
            track(
              await api(root + "/generate", "POST", {
                prompt: v.prompt,
                profile,
              }),
            )
          }
        >
          <label>
            Extra direction
            <textarea
              name="prompt"
              placeholder="Optional constraints or focus"
            />
          </label>
        </Form>
      </section>
      <JobPanel job={job} />
      <div class="filterbar">
        <div class="segments">
          {["new", "greenlit", "rejected"].map((f) => (
            <button aria-pressed={filter === f} onClick={() => set(f)}>
              {f}
            </button>
          ))}
        </div>
        <button onClick={() => openDialog({})}>＋ Note an idea</button>
      </div>
      {dialog && (
        <IdeaDialog
          root={root}
          idea={dialog.idea}
          close={() => openDialog(null)}
          done={() => !dialog.idea && set("new")}
          profile={profile}
        />
      )}
      {!state.data ? (
        <Feedback state={state} />
      ) : (
        <>
          {!state.data.some((i) => i.status === filter) && (
            <p class="empty">No {filter} ideas.</p>
          )}
          {state.data
            .filter((i) => i.status === filter)
            .map((i) => (
              <article class="panel" key={i.id}>
                {i.image && (
                  <img
                    class="concept"
                    alt={i.title}
                    src={
                      "/files/projects/" +
                      p +
                      "/ideas/" +
                      encodeURIComponent(i.image) +
                      "?v=" +
                      (i.image_rev || 0)
                    }
                  />
                )}
                <div class="row">
                  <h2>{i.title}</h2>
                  <Chip>
                    {i.source === "manual" ? "Your idea" : "Score " + i.score}
                  </Chip>
                </div>
                {i.summary && <p>{i.summary}</p>}
                {i.reason && <p>{i.reason}</p>}
                {i.source !== "manual" && (
                  <dl>
                    {[
                      "printed_parts",
                      "extra_parts",
                      "filament",
                      "orientation",
                      "structure_notes",
                      "effort",
                    ].map((k) => (
                      <>
                        <dt>{k.replace("_", " ")}</dt>
                        <dd>
                          {Array.isArray(i[k]) ? i[k].join(", ") : i[k] || "—"}
                        </dd>
                      </>
                    ))}
                  </dl>
                )}
                {(i.image_brief || i.status === "new") && (
                  <ImageBrief key={i.image_brief || ""} root={root} i={i} />
                )}
                <div class="ideaactions">
                  {i.status === "new" && (
                    <>
                      <Form
                        inline
                        label={
                          <>
                            <Icon name="check" /> Greenlight
                          </>
                        }
                        submit={async (v) => {
                          await api(root + "/" + i.id + "/greenlight", "POST", {
                            part_name: v.part_name || null,
                          });
                          set("greenlit");
                          refresh();
                        }}
                      >
                        <input
                          name="part_name"
                          aria-label="Part name (optional)"
                          placeholder="Part name (optional)"
                        />
                      </Form>
                      <Action
                        run={async () => {
                          await api(root + "/" + i.id + "/reject", "POST");
                          refresh();
                        }}
                      >
                        <Icon name="cross" /> Reject
                      </Action>
                    </>
                  )}
                  {(!i.image || i.status === "new") && (
                    <Action
                      run={async () =>
                        track(
                          await api(root + "/" + i.id + "/image", "POST", {
                            profile,
                          }),
                        )
                      }
                    >
                      <Icon name="image" />{" "}
                      {i.image ? "Regenerate image" : "Generate image"}
                    </Action>
                  )}
                  {i.image_brief && i.status === "new" && (
                    <Action
                      run={async () =>
                        track(
                          await api(root + "/" + i.id + "/image", "POST", {
                            rebrief: true,
                            profile,
                          }),
                        )
                      }
                    >
                      <Icon name="image" /> New brief + image
                    </Action>
                  )}
                  {i.status === "new" && (
                    <button onClick={() => openDialog({ idea: i })}>Edit</button>
                  )}
                </div>
                {i.part && (
                  <div class="row">
                    <a href={partLink(p, i.part)}>Open part</a>
                    <Action
                      run={async () => {
                        track(
                          await api(
                            "/api/projects/" + p + "/parts/" + i.part + "/run",
                            "POST",
                            {},
                          ),
                        );
                        location.hash = partLink(p, i.part);
                      }}
                    >
                      Start CAD now
                    </Action>
                  </div>
                )}
              </article>
            ))}
        </>
      )}
    </>
  );
}
export function Project({ p, ideas }) {
  const { rev, meta, refresh } = useApp(),
    url = "/api/projects/" + p,
    state = useData(url, rev),
    [create, show] = useState(false),
    [filter, set] = useState("");
  if (!state.data) return <Feedback state={state} />;
  const project = state.data,
    parts = project.parts.filter((m) => !filter || m.status === filter);
  return (
    <>
      <Head title={p} back={{ href: "#/projects", text: "Projects" }}>
        <button class="primary" onClick={() => show(true)}>
          ＋ New part
        </button>
      </Head>
      <div class="tabs">
        <a aria-current={!ideas ? "page" : undefined} href={projLink(p)}>
          Parts ({project.parts.length})
        </a>
        <a
          aria-current={ideas ? "page" : undefined}
          href={projLink(p) + "/ideas"}
        >
          Ideas ({project.ideas.length})
        </a>
      </div>
      {ideas ? (
        <Ideas p={p} project={project} />
      ) : (
        <>
          <Editor
            title="Context"
            text={project.context}
            url={url + "/context"}
          />
          <Photos p={p} photos={project.photos || []} />
          <div class="sectionline">
            <h2>Part index</h2>
            <label>
              Status
              <select value={filter} onChange={(e) => set(e.target.value)}>
                <option value="">All statuses</option>
                {meta.statuses.map((s) => (
                  <option>{s}</option>
                ))}
              </select>
            </label>
          </div>
          {parts.length ? (
            parts.map((m) => (
              <a class="indexrow" href={partLink(p, m.name)}>
                {m.iterations > 0 && (
                  <img
                    class="thumb"
                    alt=""
                    src={
                      "/files/projects/" +
                      p +
                      "/parts/" +
                      m.name +
                      "/out/render_iso.png?v=" +
                      encodeURIComponent(m.updated) +
                      "-" +
                      rev
                    }
                    onError={(e) => (e.target.hidden = true)}
                  />
                )}
                <div>
                  <h3>{m.title}</h3>
                  <small>
                    {m.filament || "Filament unassigned"} · {m.iterations}{" "}
                    iterations · {usd(m.cost_usd)}
                  </small>
                </div>
                <Chip>{m.status}</Chip>
              </a>
            ))
          ) : (
            <div class="empty">
              <h3>{filter ? "No matching parts" : "No parts yet"}</h3>
              <p>
                {filter
                  ? "Choose another status."
                  : "Add a part from a sketch or greenlight a project idea."}
              </p>
            </div>
          )}
        </>
      )}
      {create && (
        <Dialog title="New part" close={() => show(false)}>
          <Form
            label="Create part"
            primary
            submit={async (v) => {
              const m = await api(url + "/parts", "POST", {
                ...v,
                filament: v.filament || null,
                copies: Number(v.copies),
              });
              refresh();
              location.hash = partLink(p, m.name);
            }}
          >
            <Slug label="Part name" />
            <label>
              Title
              <input name="title" />
            </label>
            <Filaments />
            <label>
              Copies
              <input
                name="copies"
                type="number"
                min="1"
                defaultValue="1"
                required
              />
            </label>
          </Form>
        </Dialog>
      )}
    </>
  );
}
