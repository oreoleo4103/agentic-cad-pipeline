"""Child process: execute part.py, export, measure, render. No LLM involved.

Usage: python -m cadpipe.runner_child <part_dir> <printer_json>

Contract for part.py:
- build123d script, modelled in PRINT ORIENTATION (Z up = build direction, bed at the lowest Z).
- Assigns the final solid to a module-level variable named `part` (or `result`).

Writes into <part_dir>/out/: part.stl, part.step, render_{iso,front,top,right}.png, report.json.
"""
from __future__ import annotations

import json
import math
import runpy
import sys
import traceback
from pathlib import Path

VIEWS = {"iso": (30, -60), "front": (0, -90), "top": (90, -90), "right": (0, 0)}


def _mesh(shape, tol: float = 0.2):
    import numpy as np
    verts, tris = shape.tessellate(tol, 0.3)
    v = np.array([[p.X, p.Y, p.Z] for p in verts], dtype=float)
    t = np.array(tris, dtype=int)
    return v, t


def _printability(v, t, printer: dict) -> dict:
    import numpy as np
    if len(t) == 0:
        return {"error": "empty mesh"}
    a, b, c = v[t[:, 0]], v[t[:, 1]], v[t[:, 2]]
    cross = np.cross(b - a, c - a)
    area = np.linalg.norm(cross, axis=1) / 2
    n = cross / np.maximum(np.linalg.norm(cross, axis=1, keepdims=True), 1e-12)
    zmin = v[:, 2].min()
    cz = (a[:, 2] + b[:, 2] + c[:, 2]) / 3
    on_bed = (n[:, 2] < -0.999) & (cz - zmin < 0.05)
    lim = math.cos(math.radians(90 - float(printer.get("overhang_max_deg", 45))))
    # Face pointing down more steeply than the allowed overhang angle, and not on the bed.
    overhang = (n[:, 2] < -lim) & ~on_bed
    bv = printer.get("build_volume_mm", [256, 256, 256])
    size = v.max(axis=0) - v.min(axis=0)
    flags = []
    bed_area = float(area[on_bed].sum())
    oh_area = float(area[overhang].sum())
    if bed_area < 1.0:
        flags.append("no flat face on the bed: part will need supports or a different orientation")
    if oh_area > 1.0:
        flags.append(f"{oh_area:.0f} mm² of overhang steeper than {printer.get('overhang_max_deg', 45)}°: needs supports or a chamfer")
    if any(size[i] > bv[i] for i in range(3)):
        flags.append(f"exceeds build volume {bv}")
    if abs(zmin) > 0.01:
        flags.append(f"lowest point is at Z={zmin:.2f}, expected 0 (bed)")
    return {"bed_contact_mm2": round(bed_area, 1), "overhang_mm2": round(oh_area, 1),
            "flags": flags, "triangles": int(len(t))}


def _render(v, t, out: Path) -> list[str]:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    import numpy as np
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection

    tris = v[t]
    cross = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    n = cross / np.maximum(np.linalg.norm(cross, axis=1, keepdims=True), 1e-12)
    light = np.array([0.4, -0.5, 0.75])
    light /= np.linalg.norm(light)
    shade = 0.35 + 0.65 * np.clip(n @ light, 0, 1)
    colors = np.stack([shade * 0.80, shade * 0.82, shade * 0.86, np.ones_like(shade)], axis=1)
    lo, hi = v.min(axis=0), v.max(axis=0)
    span = np.maximum(hi - lo, 1e-6)
    files = []
    for name, (elev, azim) in VIEWS.items():
        fig = plt.figure(figsize=(6, 6), dpi=110)
        ax = fig.add_subplot(111, projection="3d")
        ax.add_collection3d(Poly3DCollection(tris, facecolors=colors, edgecolors="none"))
        ax.set_xlim(lo[0], hi[0]); ax.set_ylim(lo[1], hi[1]); ax.set_zlim(lo[2], hi[2])
        ax.set_box_aspect(span.copy())  # matplotlib normalises in place
        ax.view_init(elev=elev, azim=azim)
        ax.set_xlabel("X"); ax.set_ylabel("Y"); ax.set_zlabel("Z")
        ax.set_title(f"{name}  {span[0]:.1f} × {span[1]:.1f} × {span[2]:.1f} mm", fontsize=9)
        f = out / f"render_{name}.png"
        fig.savefig(f, bbox_inches="tight")
        plt.close(fig)
        files.append(f.name)
    return files


def main() -> int:
    part_dir = Path(sys.argv[1])
    printer = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
    out = part_dir / "out"
    out.mkdir(exist_ok=True)
    for old in list(out.glob("render_*.png")) + [out / "part.stl", out / "part.step"]:
        old.unlink(missing_ok=True)
    report: dict = {"ok": False}
    try:
        ns = runpy.run_path(str(part_dir / "part.py"), run_name="__cadpipe__")
        shape = ns.get("part", ns.get("result"))
        if shape is None:
            raise RuntimeError("part.py must assign the final solid to a variable named `part`")
        if hasattr(shape, "part") and not hasattr(shape, "tessellate"):
            shape = shape.part  # BuildPart context
        from build123d import export_step, export_stl
        export_stl(shape, str(out / "part.stl"))
        export_step(shape, str(out / "part.step"))
        bb = shape.bounding_box()
        v, t = _mesh(shape)
        report = {
            "ok": True,
            "valid": bool(shape.is_valid) if not callable(getattr(shape, "is_valid", None)) else bool(shape.is_valid()),
            "solids": len(shape.solids()),
            "volume_mm3": round(float(shape.volume), 2),
            "area_mm2": round(float(shape.area), 2),
            "bbox": {"min": [round(bb.min.X, 3), round(bb.min.Y, 3), round(bb.min.Z, 3)],
                     "max": [round(bb.max.X, 3), round(bb.max.Y, 3), round(bb.max.Z, 3)],
                     "size": [round(bb.size.X, 3), round(bb.size.Y, 3), round(bb.size.Z, 3)]},
            "printability": _printability(v, t, printer),
            "renders": _render(v, t, out),
            "exports": ["part.stl", "part.step"],
        }
        if report["solids"] != 1:
            report["printability"]["flags"].append(f"{report['solids']} separate solids (expected 1)")
        if not report["valid"]:
            report["printability"]["flags"].append("shape is not a valid solid")
    except Exception as e:  # noqa: BLE001 - report everything back to the loop
        report = {"ok": False, "error": f"{type(e).__name__}: {e}",
                  "traceback": traceback.format_exc()[-4000:]}
    (out / "report.json").write_text(json.dumps(report, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
