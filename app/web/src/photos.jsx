import { useEffect, useRef, useState } from "preact/hooks";
import { api, useApp, Chip, usePasteImage } from "./shared";

// Shrink in the browser before upload: phone photos are 12–50 MP, the server keeps 1600 px anyway.
// Decoding straight to the target width keeps memory low on phones (a full 50 MP decode is ~200 MB).
// createImageBitmap applies the EXIF orientation; the canvas drops EXIF (incl. GPS).
async function shrink(file, maxSide = 1600) {
  try {
    const big = file.size > 600 * 1024;
    const bmp = await createImageBitmap(
      file,
      big
        ? { imageOrientation: "from-image", resizeWidth: maxSide, resizeQuality: "high" }
        : { imageOrientation: "from-image" },
    );
    const scale = Math.min(1, (big ? 2 * maxSide : maxSide) / Math.max(bmp.width, bmp.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bmp.width * scale);
    canvas.height = Math.round(bmp.height * scale);
    canvas.getContext("2d").drawImage(bmp, 0, 0, canvas.width, canvas.height);
    bmp.close?.();
    const blob = await new Promise((ok) =>
      canvas.toBlob(ok, "image/jpeg", 0.9),
    );
    canvas.width = canvas.height = 0; // free the backing store now
    return blob ? new File([blob], "photo.jpg", { type: "image/jpeg" }) : file;
  } catch {
    return file; // let the server try (it gives a clear error if it can't read it)
  }
}

// In-page camera. The system camera app (<input capture>) sends the browser to the background, and
// Android often kills the tab meanwhile ("not enough memory to complete the previous operation").
// getUserMedia keeps everything inside the page. Needs HTTPS (tailscale serve) or localhost.
function Camera({ onShot, onFallback, close }) {
  const video = useRef(),
    [stream, setStream] = useState(null),
    [facing, setFacing] = useState("environment"),
    [error, fail] = useState("");
  useEffect(() => {
    let live = true,
      s = null;
    navigator.mediaDevices
      .getUserMedia({
        audio: false,
        video: {
          facingMode: { ideal: facing },
          width: { ideal: 1920 },
          height: { ideal: 1440 },
        },
      })
      .then((st) => {
        s = st;
        if (!live) return st.getTracks().forEach((t) => t.stop());
        setStream(st);
        video.current.srcObject = st;
      })
      .catch((e) =>
        fail(
          e.name === "NotAllowedError"
            ? "Camera permission denied. Allow it in the browser's site settings, or use the gallery."
            : "Camera not available: " + e.message,
        ),
      );
    return () => {
      live = false;
      s?.getTracks().forEach((t) => t.stop());
    };
  }, [facing]);
  async function shoot() {
    const v = video.current;
    if (!v?.videoWidth) return;
    const c = document.createElement("canvas");
    c.width = v.videoWidth;
    c.height = v.videoHeight;
    c.getContext("2d").drawImage(v, 0, 0);
    const blob = await new Promise((ok) => c.toBlob(ok, "image/jpeg", 0.92));
    c.width = c.height = 0;
    stream?.getTracks().forEach((t) => t.stop());
    onShot(new File([blob], "camera.jpg", { type: "image/jpeg" }));
  }
  return (
    <div class="camerasheet" role="dialog" aria-label="Camera">
      {error ? (
        <div class="cameraerror">
          <p class="error" role="alert">
            {error}
          </p>
          <div class="row">
            <button class="primary" onClick={onFallback}>
              Use the camera app
            </button>
            <button onClick={close}>Close</button>
          </div>
        </div>
      ) : (
        <video ref={video} autoplay playsinline muted />
      )}
      {!error && (
        <div class="camerabar">
          <button onClick={close}>Cancel</button>
          <button
            class="shutter"
            aria-label="Take photo"
            disabled={!stream}
            onClick={shoot}
          />
          <button
            onClick={() =>
              setFacing(facing === "environment" ? "user" : "environment")
            }
          >
            Flip
          </button>
        </div>
      )}
    </div>
  );
}

function Picker({ onPick }) {
  const cameraApp = useRef(),
    gallery = useRef(),
    [camera, setCamera] = useState(false);
  const inPage = !!navigator.mediaDevices?.getUserMedia && window.isSecureContext;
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
        onClick={() => (inPage ? setCamera(true) : cameraApp.current.click())}
      >
        Take photo
      </button>
      <button type="button" onClick={() => gallery.current.click()}>
        <span class="camera">Choose from gallery</span>
        <span class="nocamera">Upload image</span>
      </button>
      <input
        ref={cameraApp}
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
      {camera && (
        <Camera
          onShot={(f) => {
            setCamera(false);
            onPick(f);
          }}
          onFallback={() => {
            setCamera(false);
            cameraApp.current.click();
          }}
          close={() => setCamera(false)}
        />
      )}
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
    // read the field itself: on Android the keyboard may not have committed the last word to state yet
    const text = new FormData(e.currentTarget).get("caption") ?? caption;
    setBusy(true);
    fail("");
    try {
      const data = new FormData();
      data.append("file", file, file.name || "photo.jpg");
      data.append("caption", text);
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
          name="caption"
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
    [file, setFile] = useState(null),
    [preparing, setPreparing] = useState(false);
  async function pick(f) {
    setPreparing(true);
    try {
      setFile(await shrink(f)); // shrink first, so preview and upload never hold the full-size photo
    } finally {
      setPreparing(false);
    }
  }
  usePasteImage(pick, !file && !preparing);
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
      {preparing ? (
        <p class="muted" role="status">
          Preparing photo…
        </p>
      ) : file ? (
        <Pending
          key={file}
          file={file}
          url={url}
          done={() => setFile(null)}
        />
      ) : (
        <>
          <Picker onPick={pick} />
          <p class="muted nocamera pastehint">
            <small>Or paste an image (Ctrl+V).</small>
          </p>
        </>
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
