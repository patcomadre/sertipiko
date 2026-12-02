"""Stage 6 - Generate: batch-render certificate PDFs to disk."""
from pathlib import Path

from pipeline.base import PipelineContext, PipelineStage
from services import repository
from services.pdf_renderer import render_certificate


def certificate_path(output_dir: str | Path, seminar_id: int, code: str) -> Path:
    return Path(output_dir) / f"seminar_{seminar_id:04d}" / f"{code}.pdf"


class GenerateStage(PipelineStage):
    """Writes one PDF per issued certificate. Rows pass through unchanged."""

    name = "Generate"

    def __init__(self, output_dir: str | Path, base_url: str, render=render_certificate):
        self._output_dir = Path(output_dir)
        self._base_url = base_url
        self._render = render

    def run(self, ctx: PipelineContext) -> list:
        self.skipped = not ctx.options.get("render_pdfs", True)
        if self.skipped:
            ctx.stats["pdfs_written"] = 0
            ctx.stats["generate_note"] = "PDFs are rendered on download (render_pdfs=False)."
            return ctx.rows
        written = 0
        for code in ctx.certificate_codes:
            cert = repository.get_certificate(ctx.conn, code)
            pdf_bytes = self._render(repository.certificate_render_data(cert, self._base_url))
            path = certificate_path(self._output_dir, ctx.seminar.id, code)
            path.parent.mkdir(parents=True, exist_ok=True)
            with open(path, "wb") as fh:
                fh.write(pdf_bytes)
            written += 1
        ctx.stats["pdfs_written"] = written
        return ctx.rows
