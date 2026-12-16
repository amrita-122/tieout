import type { Box, PageRef } from "../api";
import { api } from "../api";

/** A rendered filing page with highlight boxes (PDF points, top-left origin; ADR 0015). */
export function PageView({
  page,
  label,
  extraBoxes = [],
}: {
  page: PageRef | null;
  label: string;
  extraBoxes?: Box[];
}) {
  if (!page)
    return (
      <figure className="page page-empty">
        <figcaption>{label}</figcaption>
        <p>No page located for this side.</p>
      </figure>
    );
  const style = (b: Box) => ({
    left: `${(b.l / page.width) * 100}%`,
    top: `${(b.t / page.height) * 100}%`,
    width: `${((b.r - b.l) / page.width) * 100}%`,
    height: `${((b.b - b.t) / page.height) * 100}%`,
  });
  return (
    <figure className="page">
      <figcaption>
        {label} · {page.document} · page {page.page_no + 1}
      </figcaption>
      <div className="page-canvas">
        <img src={api.image(page.image_url)} alt={`${page.document} page ${page.page_no + 1}`} />
        {page.boxes.map((b, i) => (
          <div key={`h${i}`} className="hl" style={style(b)} />
        ))}
        {extraBoxes
          .filter((b) => b.page_no === page.page_no)
          .map((b, i) => (
            <div key={`c${i}`} className="hl hl-cite" style={style(b)} />
          ))}
      </div>
    </figure>
  );
}
