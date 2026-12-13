import { render } from "preact";
import { useEffect, useState, useRef } from "preact/hooks";
import {
  api,
  active,
  Context,
  usd,
  useData,
  Feedback,
  projLink,
  partLink,
  HeaderProfile,
} from "./shared";
import { Projects, Project } from "./projects";
import { Part } from "./part";
import { Queue, Settings } from "./operations";
import "./style.css";

function Shell() {
  const [route, setRoute] = useState(location.hash),
    [rev, setRev] = useState(0),
    [notice, setNotice] = useState(null),
    [jobs, setJobs] = useState([]);
  const known = useRef(new Map()),
    refresh = () => setRev((x) => x + 1),
    notify = (text, error = false) => setNotice({ text, error });
  const meta = useData("/api/meta"),
    queue = useData("/api/queue", rev);
  useEffect(() => {
    function go() {
      setRoute(location.hash);
      setNotice(null);
      window.scrollTo(0, 0);
    }
    window.addEventListener("hashchange", go);
    return () => window.removeEventListener("hashchange", go);
  }, []);
  function track(j) {
    known.current.set(j.id, j);
    setJobs([...known.current.values()]);
    refresh();
  }
  useEffect(() => {
    let stop = false,
      timer,
      cycle = 0;
    async function discoverJobs() {
      if (!known.current.size && cycle === 1) return api("/api/jobs?limit=500");
      const latest = await api("/api/jobs?limit=1");
      // A new submission may be one of several made between discovery checks.
      if (latest.length && !known.current.has(latest[0].id))
        return api("/api/jobs?limit=500");
      return [];
    }
    async function poll() {
      try {
        const pending = [...known.current.values()].filter(active);
        const discover = cycle++ % 5 === 0;
        const update = await Promise.all([
          discover ? discoverJobs() : [],
          ...pending.map((j) => api("/api/jobs/" + j.id)),
        ]);
        if (stop) return;
        let changed = false;
        for (const j of [...update[0], ...update.slice(1)]) {
          const old = known.current.get(j.id);
          if ((old && active(old) && !active(j)) || (!old && cycle > 1))
            changed = true;
          known.current.set(j.id, j);
        }
        setJobs(
          [...known.current.values()].sort((a, b) =>
            b.created.localeCompare(a.created),
          ),
        );
        if (changed) refresh();
      } catch (e) {
        if (!stop) notify(e.message, true);
      }
      if (!stop) timer = setTimeout(poll, 2000);
    }
    poll();
    return () => {
      stop = true;
      clearTimeout(timer);
    };
  }, []);
  const [, page = "projects", p, section, n] = route
    .replace(/^#/, "")
    .split("/");
  const job = jobs.find((j) => j.status === "running") || jobs.find(active);
  const shared = { meta: meta.data, refresh, rev, notify, jobs, track };
  const jobHref =
    job &&
    (job.part
      ? partLink(job.project, job.part)
      : projLink(job.project) + "/ideas");
  const groups = queue.data?.groups || [];
  return (
    <Context.Provider value={shared}>
      <a
        class="skip"
        href="#content"
        onClick={(e) => {
          e.preventDefault();
          document.querySelector("main").focus();
        }}
      >
        Skip to content
      </a>
      <header class="top">
        <a class="brand" href="#/projects">
          <i class="mark" aria-hidden="true" />
          CAD<span>PIPELINE</span>
        </a>
        <nav>
          {["projects", "queue", "settings"].map((tab) => (
            <a
              aria-current={page === tab ? "page" : undefined}
              href={"#/" + tab}
            >
              {tab[0].toUpperCase() + tab.slice(1)}
              {tab === "queue" && groups.length > 0 && (
                <small
                  title={groups
                    .map((g) => g.key + " " + g.items.length)
                    .join(" · ")}
                >
                  {groups.reduce((n, g) => n + g.items.length, 0)}
                </small>
              )}
            </a>
          ))}
        </nav>
        {job ? (
          <a class="signal" href={jobHref}>
            <i />
            {job.step || job.status} · {usd(job.cost_usd)}
          </a>
        ) : (
          <span class="signal">
            <i />
            Worker idle
          </span>
        )}
        <HeaderProfile />
      </header>
      <main id="content" tabIndex="-1">
        {notice && (
          <div
            role={notice.error ? "alert" : "status"}
            class={"notice " + (notice.error ? "error" : "")}
          >
            {notice.text}
            <button
              onClick={() => setNotice(null)}
              aria-label="Dismiss message"
            >
              ×
            </button>
          </div>
        )}
        {queue.error && <p class="error">{queue.error}</p>}
        {!meta.data ? (
          <Feedback state={meta} />
        ) : page === "settings" ? (
          <Settings />
        ) : page === "queue" ? (
          <Queue />
        ) : p ? (
          section === "parts" && n ? (
            <Part key={p + "/" + n} p={p} n={n} />
          ) : (
            <Project key={p} p={p} ideas={section === "ideas"} />
          )
        ) : (
          <Projects />
        )}
      </main>
    </Context.Provider>
  );
}
render(<Shell />, document.querySelector("#app"));
