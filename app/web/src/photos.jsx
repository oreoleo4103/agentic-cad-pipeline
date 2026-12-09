import { useEffect, useRef, useState } from "preact/hooks";
import { api, useApp, Chip } from "./shared";

// Shrink in the browser before upload: phone photos are 3–12 MB, the server keeps 1600 px anyway.
// createImageBitmap applies the EXIF orientation; the canvas drops EXIF (incl. GPS).
async function shrink(file, maxSide = 2048) {
  try {
    const bmp = await createImageBitmap(file, { imageOrientation: "from-image" });
    const scale = Math.min(1, maxSide / Math.max(bmp.width, bmp.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bmp.width * scale);
    canvas.height = Math.round(bmp.height * scale);
    canvas.getContext("2d").drawImage(bmp, 0, 0, canvas.width, canvas.height);
    bmp.close?.();
    const blob = await new Promise((ok) =>
      canvas.toBlob(ok, "image/jpeg", 0.9),
    );
    return blob || file;
  } catch {
    return file; // let the server try (it gives a clear error if it can't read it)
  }
}

function Picker({ onPick }) {
  const camera = useRef(),
    gallery = useRef();
  const pick = (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (f) onPick(f);
  };
  return (
    <div class="row photopicker">
      <button
        type="button"
        class="primary camera"
        onClick={() => camera.current.click()}
      >
        Take photo
      </button>
      <button type="button" onClick={() => gallery.current.click()}>
        <span class="camera">Choose from gallery</span>
        <span class="nocamera">Upload image</span>
      </button>
      <input
        ref={camera}
        type="file"
        accept="image/*"
        capture="environment"
        hidden
        onChange={pick}
      />
      <input
        ref={gallery}
        type="file"
        accept="image/*"
        hidden
        onChange={pick}
      />
    </div>
  );
}

function Pending({ file, url, done }) {
  const { refresh, notify } = useApp(),
    [preview, setPreview] = useState(""),
    [caption, setCaption] = useState(""),
    [busy, setBusy] = useState(false),
    [error, fail] = useState("");
  useEffect(() => {
    const u = URL.createObjectURL(file);
    setPreview(u);
    return () => URL.revokeObjectURL(u);
  }, [file]);
  async function upload(e) {
    e.preventDefault();
    setBusy(true);
    fail("");
    try {
      const data = new FormData();
      data.append("file", await shrink(file), file.name || "photo.jpg");
      data.append("caption", caption);
      const rec = await api(url, "POST", data);
      refresh();
      notify("Added " + rec.id);
      done();
    } catch (err) {
      fail(err.message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <form class="photonew" onSubmit={upload}>
      {preview && <img src={preview} alt="Selected photo" />}
      <label>
        What's in this photo? (optional)
        <textarea
          rows="3"
          maxLength={2000}
          value={caption}
          onInput={(e) => setCaption(e.target.value)}
          placeholder="e.g. Desk from the left. The monitor arm clamp is where I want a headphone hook."
        />
        <small>Stored with this photo, so the agents know what you mean.</small>
      </label>
      {error && (
        <p class="error" role="alert">
          {error}
        </p>
      )}
      <div class="row">
        <button class="primary" disabled={busy}>
          {busy ? "Uploading…" : "Add photo"}
        </button>
        <button type="button" disabled={busy} onClick={done}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function PhotoCard({ photo, url }) {
  const { refresh, notify } = useApp(),
    [editing, edit] = useState(false),
    [text, setText] = useState(photo.caption),
    [busy, setBusy] = useState(false);
  async function run(fn) {
    setBusy(true);
    try {
      await fn();
    } catch (e) {
      notify(e.message, true);
    } finally {
      setBusy(false);
    }
  }
  return (
    <article class="photo">
      <a href={photo.url} target="_blank" rel="noreferrer">
        <img src={photo.url} alt={photo.caption || photo.id} loading="lazy" />
      </a>
      <div class="photobody">
        <Chip>{photo.id}</Chip>
        {editing ? (
          <>
            <textarea
              rows="3"
              maxLength={2000}
              value={text}
              aria-label={"Description of " + photo.id}
              onInput={(e) => setText(e.target.value)}
            />
            <div class="row">
              <button
                class="primary"
                disabled={busy}
                onClick={() =>
                  run(async () => {
                    await api(url + "/" + photo.id, "PATCH", { text });
                    edit(false);
                    refresh();
                  })
                }
              >
                Save
              </button>
              <button
                disabled={busy}
                onClick={() => {
                  setText(photo.caption);
                  edit(false);
                }}
              >
                Cancel
              </button>
            </div>
          </>
        ) : (
          <>
            <p class={photo.caption ? "" : "muted"}>
              {photo.caption || "No description"}
            </p>
            <div class="row">
              <button disabled={busy} onClick={() => edit(true)}>
                Edit
              </button>
              <button
                disabled={busy}
                onClick={() =>
                  confirm("Delete " + photo.id + "? Its label won't be reused.") &&
                  run(async () => {
                    await api(url + "/" + photo.id, "DELETE");
                    refresh();
                    notify(photo.id + " deleted");
                  })
                }
              >
                Delete
              </button>
            </div>
          </>
        )}
      </div>
    </article>
  );
}

export function Photos({ p, photos }) {
  const url = "/api/projects/" + p + "/photos",
    [file, setFile] = useState(null);
  return (
    <section class="panel">
      <div class="sectionline">
        <h2>Photos</h2>
        <small>{photos.length} in context</small>
      </div>
      <p class="muted">
        The idea and spec agents see these with their descriptions. Refer to
        one as <strong>IMG-n</strong> in the context or an instruction.
      </p>
      {file ? (
        <Pending
          key={file}
          file={file}
          url={url}
          done={() => setFile(null)}
        />
      ) : (
        <Picker onPick={setFile} />
      )}
      {photos.length > 0 && (
        <div class="photogrid">
          {[...photos].reverse().map((ph) => (
            <PhotoCard key={ph.id + ph.caption} photo={ph} url={url} />
          ))}
        </div>
      )}
    </section>
  );
}
