import { useEffect, useRef, useState } from "react";
import {
  ArrowUpRight,
  FileText,
  Search,
  Upload,
  Layers,
  GitCompareArrows,
  LogOut,
  ArrowRight,
  X,
} from "lucide-react";
import { api, Doc, key } from "./api";
import Review from "./Review";

type Result = {
  document_id: string;
  filename: string;
  text: string;
  page: number;
  score?: number;
};
export default function App() {
  const [authenticated, setAuthenticated] = useState(Boolean(key()));
  const [secret, setSecret] = useState("");
  const [tab, setTab] = useState("documents");
  const [documents, setDocuments] = useState<Doc[]>([]);
  const [total, setTotal] = useState(0);
  const [offset, setOffset] = useState(0);
  const [selected, setSelected] = useState<string | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [query, setQuery] = useState("");
  const [mode, setMode] = useState("hybrid");
  const [results, setResults] = useState<Result[] | null>(null);
  const [left, setLeft] = useState(""),
    [right, setRight] = useState("");
  const [comparison, setComparison] = useState<
    | {
        invoice_number: string;
        status: string;
        differences: Record<string, { left: unknown; right: unknown }>;
      }[]
    | null
  >(null);
  const input = useRef<HTMLInputElement>(null);
  const load = () =>
    api<{ items: Doc[]; total: number }>(`/documents?offset=${offset}`)
      .then((r) => {
        setDocuments(r.items);
        setTotal(r.total);
      })
      .catch((e) => setError(e.message));
  useEffect(() => {
    if (!authenticated) return;
    load();
    const timer = setInterval(load, 4000);
    return () => clearInterval(timer);
  }, [authenticated, offset]);
  async function signIn(e: React.FormEvent) {
    e.preventDefault();
    sessionStorage.setItem("workspace-key", secret);
    try {
      await api("/documents");
      setAuthenticated(true);
      setError("");
    } catch (e) {
      sessionStorage.removeItem("workspace-key");
      setError((e as Error).message);
    }
  }
  async function upload(files: FileList | null) {
    if (!files?.length) return;
    setBusy(true);
    setError("");
    const form = new FormData();
    Array.from(files).forEach((file) => form.append("files", file));
    try {
      await api("/documents", { method: "POST", body: form });
      await load();
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
      if (input.current) input.current.value = "";
    }
  }
  async function search(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      const r = await api<{ results: Result[] }>(
        `/search?q=${encodeURIComponent(query)}&mode=${mode}`,
      );
      setResults(r.results);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  async function compare() {
    setBusy(true);
    setError("");
    try {
      const r = await api<{ results: NonNullable<typeof comparison> }>(
        "/compare",
        {
          method: "POST",
          body: JSON.stringify({ left_id: left, right_id: right }),
        },
      );
      setComparison(r.results);
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }
  if (!authenticated)
    return (
      <main className="login">
        <div className="brand">
          <span className="brand-mark">
            <Layers size={23} />
          </span>
          LedgerLens
        </div>
        <span className="eyebrow">YOUR DOCUMENTS, ACCOUNTED FOR.</span>
        <h1>
          A clearer view
          <br />
          of every invoice.
        </h1>
        <p>Extract, verify, and find the details that matter.</p>
        <form onSubmit={signIn}>
          <label>
            Workspace key
            <input
              type="password"
              autoComplete="current-password"
              required
              value={secret}
              onChange={(e) => setSecret(e.target.value)}
              placeholder="Enter your workspace key"
            />
          </label>
          <button className="primary">
            Open workspace <ArrowRight size={18} />
          </button>
        </form>
        {error && (
          <p className="error" role="alert">
            {error}
          </p>
        )}
        <small>Your key stays in this browser tab's session.</small>
      </main>
    );
  const reviewing = documents.filter((d) =>
    ["review", "partial", "failed"].includes(d.status),
  ).length;
  return (
    <div className="app-shell">
      <aside className="sidebar">
        <a
          className="brand"
          href="#"
          onClick={() => {
            setSelected(null);
            setTab("documents");
          }}
        >
          <span className="brand-mark">
            <Layers size={21} />
          </span>
          LedgerLens
        </a>
        <div className="workspace-label">
          <span className="live-dot" /> PRIVATE WORKSPACE
        </div>
        <nav>
          {[
            { id: "documents", label: "Documents", icon: FileText },
            { id: "search", label: "Search", icon: Search },
            { id: "compare", label: "Cross-check", icon: GitCompareArrows },
          ].map(({ id, label, icon: Icon }) => (
            <button
              key={id}
              className={tab === id && !selected ? "active" : ""}
              onClick={() => {
                setTab(id);
                setSelected(null);
                setError("");
              }}
            >
              <Icon size={18} />
              {label}
              {id === "documents" && <span className="nav-count">{total}</span>}
            </button>
          ))}
        </nav>
        <div className="sidebar-note">
          <span className="eyebrow">FROM FILE TO FACT</span>
          <p>
            Every number.
            <br />A source behind it.
          </p>
          <div className="note-line" />
        </div>
        <button
          className="signout"
          onClick={() => {
            sessionStorage.removeItem("workspace-key");
            setAuthenticated(false);
            setSecret("");
          }}
        >
          <LogOut size={16} /> Lock workspace
        </button>
      </aside>
      <main className="main">
        <div className="topbar">
          <span>
            WORKSPACE <span className="slash">/</span>{" "}
            {selected ? "DOCUMENT REVIEW" : tab.toUpperCase()}
          </span>
          <span className="topbar-status">
            <span className="live-dot" /> Local document intelligence
          </span>
        </div>
        {error && (
          <div role="alert" className="error-banner">
            {error}
            <button aria-label="Dismiss error" onClick={() => setError("")}>
              <X size={16} />
            </button>
          </div>
        )}
        {selected ? (
          <Review id={selected} close={() => setSelected(null)} />
        ) : tab === "documents" ? (
          <>
            <header className="page-heading">
              <div>
                <span className="eyebrow">THE DOCUMENT DESK</span>
                <h1>Clarity, on record.</h1>
                <p>Your invoices and spreadsheets, ready for a closer look.</p>
              </div>
              <span className="edition">01 / DOCUMENTS</span>
            </header>
            <div className="stats">
              <div>
                <span>Documents received</span>
                <strong>{total.toString().padStart(2, "0")}</strong>
                <small>Across your workspace</small>
              </div>
              <div>
                <span>Needs your attention</span>
                <strong>
                  {reviewing.toString().padStart(2, "0")}
                  <span className="amber-dot" />
                </strong>
                <small>On this page</small>
              </div>
              <div>
                <span>Pages processed</span>
                <strong>
                  {documents
                    .reduce((n, d) => n + d.processed_pages, 0)
                    .toLocaleString()}
                </strong>
                <small>On this page</small>
              </div>
            </div>
            <input
              ref={input}
              className="hidden"
              type="file"
              aria-label="Upload documents"
              multiple
              accept=".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv"
              onChange={(e) => upload(e.target.files)}
            />
            <button
              className="upload-zone"
              disabled={busy}
              onClick={() => input.current?.click()}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                if (!busy) upload(e.dataTransfer.files);
              }}
            >
              <span className="upload-icon">
                <Upload size={24} />
              </span>
              <div>
                <strong>
                  {busy ? "Uploading documents…" : "Drop your documents here"}
                </strong>
                <span>
                  PDF, images, Excel, or CSV · Up to 20 files per upload
                </span>
              </div>
              <span className="upload-link">
                Choose files <ArrowUpRight size={17} />
              </span>
            </button>
            <section className="document-list">
              <div className="section-heading">
                <h2>
                  Document register <span>{total}</span>
                </h2>
                <span className="eyebrow">UPDATED AUTOMATICALLY</span>
              </div>
              {documents.length ? (
                <div className="table-scroll">
                  <table>
                    <thead>
                      <tr>
                        <th>DOCUMENT</th>
                        <th>STATUS</th>
                        <th>PAGES READ</th>
                        <th>RECEIVED</th>
                        <th>
                          <span className="sr-only">Open</span>
                        </th>
                      </tr>
                    </thead>
                    <tbody>
                      {documents.map((doc) => (
                        <tr key={doc.id}>
                          <td>
                            <button
                              className="file-name"
                              onClick={() => setSelected(doc.id)}
                            >
                              <span className="file-icon">
                                <FileText size={20} />
                              </span>
                              <span>
                                <strong>{doc.filename}</strong>
                                <small>
                                  {doc.filename.split(".").pop()?.toUpperCase()}{" "}
                                  · Index {doc.index_status}
                                </small>
                              </span>
                            </button>
                          </td>
                          <td>
                            <span className={`badge ${doc.status}`}>
                              {doc.status}
                            </span>
                          </td>
                          <td className="mono">{doc.processed_pages}</td>
                          <td className="muted">
                            {new Date(doc.created_at).toLocaleDateString(
                              undefined,
                              { month: "short", day: "numeric" },
                            )}
                          </td>
                          <td>
                            <button
                              className="icon-button"
                              aria-label={`Review ${doc.filename}`}
                              onClick={() => setSelected(doc.id)}
                            >
                              <ArrowUpRight size={18} />
                            </button>
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              ) : (
                <div className="empty">
                  <FileText size={32} />
                  <h2>Your first document starts here.</h2>
                  <p>
                    Upload a file to extract its details and check the numbers.
                  </p>
                </div>
              )}
              <div className="pagination">
                <span>
                  {total
                    ? `${offset + 1}–${Math.min(offset + 50, total)} of ${total}`
                    : "No documents yet"}
                </span>
                <button
                  disabled={!offset}
                  onClick={() => setOffset(offset - 50)}
                >
                  Previous
                </button>
                <button
                  disabled={offset + 50 >= total}
                  onClick={() => setOffset(offset + 50)}
                >
                  Next
                </button>
              </div>
            </section>
          </>
        ) : tab === "search" ? (
          <>
            <header className="page-heading">
              <div>
                <span className="eyebrow">FIND THE DETAIL</span>
                <h1>Ask your archive.</h1>
                <p>Search by meaning, phrase, supplier, or invoice number.</p>
              </div>
            </header>
            <form className="search-form" onSubmit={search}>
              <Search size={22} />
              <input
                aria-label="Search documents"
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                placeholder="e.g. consulting invoices from Acme"
                required
              />
              <select
                aria-label="Search mode"
                value={mode}
                onChange={(e) => setMode(e.target.value)}
              >
                <option value="hybrid">Smart search</option>
                <option value="keyword">Exact phrase</option>
              </select>
              <button className="primary" disabled={busy}>
                {busy ? "Searching…" : "Search"}
              </button>
            </form>
            <div className="search-results">
              {results === null ? (
                <div className="empty">
                  <Search size={30} />
                  <h2>A whole archive. One search.</h2>
                  <p>
                    Find relevant passages with their source document and page.
                  </p>
                </div>
              ) : !results.length ? (
                <div className="empty">
                  No matching passages. Try a different phrase or check indexing
                  status.
                </div>
              ) : (
                results.map((result, i) => (
                  <button
                    key={i}
                    className="result"
                    onClick={() => setSelected(result.document_id)}
                  >
                    <div>
                      <span className="eyebrow">
                        {result.page
                          ? `PAGE ${result.page}`
                          : "EXTRACTED RECORD"}
                      </span>
                      <ArrowUpRight size={18} />
                    </div>
                    <h2>{result.filename}</h2>
                    <p>{result.text}</p>
                  </button>
                ))
              )}
            </div>
          </>
        ) : (
          <>
            <header className="page-heading">
              <div>
                <span className="eyebrow">RECONCILE THE RECORD</span>
                <h1>Two sources. One check.</h1>
                <p>Compare invoice records across PDFs and spreadsheets.</p>
              </div>
            </header>
            <div className="compare-form">
              {[
                { label: "First document", value: left, set: setLeft },
                { label: "Compare with", value: right, set: setRight },
              ].map((field) => (
                <label key={field.label}>
                  {field.label}
                  <select
                    value={field.value}
                    onChange={(e) => field.set(e.target.value)}
                  >
                    <option value="">Select a document</option>
                    {documents
                      .filter(
                        (d) =>
                          ![
                            "queued",
                            "processing",
                            "extracting",
                            "failed",
                          ].includes(d.status),
                      )
                      .map((doc) => (
                        <option value={doc.id} key={doc.id}>
                          {doc.filename}
                        </option>
                      ))}
                  </select>
                </label>
              ))}
              <button
                className="primary"
                disabled={busy || !left || !right || left === right}
                onClick={compare}
              >
                <GitCompareArrows size={17} />
                {busy ? "Comparing…" : "Compare records"}
              </button>
            </div>
            {comparison && (
              <div className="comparison-results">
                {!comparison.length && (
                  <div className="empty">
                    No extracted invoices are available in these documents.
                  </div>
                )}
                {comparison.map((row, i) => (
                  <section className="invoice-card" key={i}>
                    <div className="section-heading">
                      <h2>{row.invoice_number || "Unidentified invoice"}</h2>
                      <span
                        className={`badge ${row.status === "matched" ? "completed" : "review"}`}
                      >
                        {row.status.replaceAll("_", " ")}
                      </span>
                    </div>
                    {Object.entries(row.differences).map(([field, values]) => (
                      <div className="difference" key={field}>
                        <strong>{field.replaceAll("_", " ")}</strong>
                        <code>{JSON.stringify(values.left)}</code>
                        <span>→</span>
                        <code>{JSON.stringify(values.right)}</code>
                      </div>
                    ))}
                  </section>
                ))}
              </div>
            )}
          </>
        )}
        <footer>
          <span>LedgerLens</span>
          <span>Extract. Verify. Find.</span>
        </footer>
      </main>
    </div>
  );
}
