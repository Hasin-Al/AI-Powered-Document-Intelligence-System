import { useEffect, useState } from "react";
import {
  ArrowLeft,
  Download,
  RotateCcw,
  Save,
  AlertTriangle,
  Check,
} from "lucide-react";
import { api, Detail, download, Invoice } from "./api";

function InvoiceEditor({ item, saved }: { item: Invoice; saved: () => void }) {
  const [draft, setDraft] = useState(JSON.stringify(item.data, null, 2));
  const [reason, setReason] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  async function save() {
    setBusy(true);
    setError("");
    try {
      await api(`/invoices/${item.id}`, {
        method: "PATCH",
        body: JSON.stringify({
          version: item.version,
          data: JSON.parse(draft),
          reason,
        }),
      });
      saved();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  return (
    <section className="invoice-card">
      <div className="section-heading">
        <div>
          <span className="eyebrow">INVOICE / VERSION {item.version}</span>
          <h2>{String(item.data.invoice_number || "Unidentified invoice")}</h2>
        </div>
        <span
          className={`badge ${item.issues.length ? "review" : "completed"}`}
        >
          {item.issues.length
            ? `${item.issues.length} checks to review`
            : "Checks passed"}
        </span>
      </div>
      <div className="field-grid">
        {[
          "supplier_name",
          "customer_name",
          "invoice_date",
          "currency",
          "subtotal",
          "tax",
          "total",
        ].map((field) => (
          <div key={field}>
            <span>{field.replaceAll("_", " ")}</span>
            <strong>{String(item.data[field] ?? "Not found")}</strong>
          </div>
        ))}
      </div>
      {item.issues.length > 0 && (
        <div className="issues">
          {item.issues.map((issue, i) => (
            <div key={i}>
              <AlertTriangle size={15} />
              <p>
                <strong>{issue.field.replaceAll("_", " ")}</strong>
                <span>{issue.message}</span>
              </p>
            </div>
          ))}
        </div>
      )}
      <details>
        <summary>Edit extracted fields and line items</summary>
        <label className="editor-label">
          Structured invoice data
          <textarea
            aria-label="Invoice JSON"
            className="json-editor"
            value={draft}
            onChange={(e) => setDraft(e.target.value)}
          />
        </label>
        <label>
          Reason for correction
          <input
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            placeholder="What did you verify in the source?"
            minLength={3}
          />
        </label>
        <button
          className="primary"
          onClick={save}
          disabled={busy || reason.trim().length < 3}
        >
          <Save size={16} />
          {busy ? "Saving…" : "Save correction"}
        </button>
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
      </details>
    </section>
  );
}

export default function Review({
  id,
  close,
}: {
  id: string;
  close: () => void;
}) {
  const [detail, setDetail] = useState<Detail | null>(null);
  const [error, setError] = useState("");
  const [offset, setOffset] = useState(0);
  const [busy, setBusy] = useState(false);
  const load = () =>
    api<Detail>(`/documents/${id}?page_offset=${offset}`)
      .then(setDetail)
      .catch((e) => setError(e.message));
  useEffect(() => {
    load();
    const timer = setInterval(load, 4000);
    return () => clearInterval(timer);
  }, [id, offset]);
  async function action(name: string) {
    setBusy(true);
    try {
      await api(`/documents/${id}/${name}`, { method: "POST" });
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (!detail)
    return (
      <div className="empty">
        {error || "Loading document…"}
        <button onClick={close}>Back to documents</button>
      </div>
    );
  const { document: doc } = detail;
  return (
    <>
      <button className="back" onClick={close}>
        <ArrowLeft size={16} /> All documents
      </button>
      <header className="page-heading">
        <div>
          <span className="eyebrow">DOCUMENT REVIEW</span>
          <h1 className="filename">{doc.filename}</h1>
          <p>
            {doc.processed_pages} pages processed · Search index:{" "}
            {doc.index_status}
          </p>
        </div>
        <div className="actions">
          <span className={`badge ${doc.status}`}>{doc.status}</span>
          <button
            onClick={() => download(doc).catch((e) => setError(e.message))}
          >
            <Download size={16} /> Source
          </button>
          {["failed", "partial"].includes(doc.status) && (
            <button disabled={busy} onClick={() => action("retry")}>
              <RotateCcw size={16} /> Retry
            </button>
          )}
          {doc.index_status === "failed" && (
            <button disabled={busy} onClick={() => action("reindex")}>
              Rebuild search
            </button>
          )}
        </div>
      </header>
      {(error || doc.error) && (
        <div role="alert" className="error-banner">
          {error || doc.error}
        </div>
      )}
      <div className="review-grid">
        <div>
          {detail.invoices.length ? (
            detail.invoices.map((item) => (
              <InvoiceEditor
                key={`${item.id}-${item.version}`}
                item={item}
                saved={load}
              />
            ))
          ) : (
            <div className="empty">
              <Check size={28} />
              <h2>
                {["queued", "processing", "extracting"].includes(doc.status)
                  ? "Processing your document"
                  : "No invoices extracted"}
              </h2>
              <p>Extracted records and validation checks will appear here.</p>
            </div>
          )}
        </div>
        <aside className="source-panel">
          <div className="section-heading">
            <h2>Source text</h2>
            <span className="eyebrow">TRACE & VERIFY</span>
          </div>
          {detail.pages.map((page) => (
            <details key={page.number} open={detail.pages.length === 1}>
              <summary>
                Page {page.number}
                {page.sheet ? ` · ${page.sheet}` : ""}
                <span className="muted">{page.source}</span>
              </summary>
              {page.error && <p className="error">{page.error}</p>}
              <pre>{page.text}</pre>
            </details>
          ))}
          <div className="pagination">
            <button disabled={!offset} onClick={() => setOffset(offset - 20)}>
              Previous pages
            </button>
            <button
              disabled={offset + 20 >= doc.total_pages}
              onClick={() => setOffset(offset + 20)}
            >
              Next pages
            </button>
          </div>
          <h2 className="history-title">Activity</h2>
          <ol className="history">
            {detail.history.map((event, i) => (
              <li key={i}>
                <strong>{event.kind.replaceAll("_", " ")}</strong>
                <time>{new Date(event.created_at).toLocaleString()}</time>
                <details>
                  <summary>Details</summary>
                  <pre>{JSON.stringify(event.details, null, 2)}</pre>
                </details>
              </li>
            ))}
          </ol>
        </aside>
      </div>
    </>
  );
}
