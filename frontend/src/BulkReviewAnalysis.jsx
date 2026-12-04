import { useMemo, useRef, useState } from "react";
import {
  UploadCloud,
  FileSpreadsheet,
  FileText,
  Trash2,
  Play,
  LoaderCircle,
  AlertCircle,
  CheckCircle2,
  Download,
  Search,
  ChevronLeft,
  ChevronRight,
  Plus,
  Info,
  BarChart3,
  MessageSquare,
  TrendingUp,
  TrendingDown,
  ShieldAlert,
} from "lucide-react";
import {
  ResponsiveContainer,
  PieChart,
  Pie,
  Cell,
  Tooltip,
  Legend,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  CartesianGrid,
} from "recharts";
import "./BulkReviewAnalysis.css";

const ALLOWED_EXTENSIONS = [".csv", ".xlsx", ".pdf"];
const MAX_FILE_SIZE_BYTES = 15 * 1024 * 1024;
const PAGE_SIZE = 25;
const SENTIMENT_COLORS = ["#16a37a", "#ef6262"];

function formatFileSize(bytes) {
  if (!bytes && bytes !== 0) return "—";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function getFileExtension(name) {
  const idx = name.lastIndexOf(".");
  return idx >= 0 ? name.slice(idx).toLowerCase() : "";
}

export default function BulkReviewAnalysis({ api }) {
  const fileInputRef = useRef(null);

  const [dragActive, setDragActive] = useState(false);
  const [selectedFile, setSelectedFile] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [uploadData, setUploadData] = useState(null);

  const [selectedColumn, setSelectedColumn] = useState("");
  const [columnCounts, setColumnCounts] = useState(null);
  const [editedReviews, setEditedReviews] = useState([]);

  const [analyzing, setAnalyzing] = useState(false);
  const [analysisResult, setAnalysisResult] = useState(null);
  const [error, setError] = useState("");

  // Results table controls
  const [searchQuery, setSearchQuery] = useState("");
  const [sentimentFilter, setSentimentFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");
  const [currentPage, setCurrentPage] = useState(1);
  const [downloadingFormat, setDownloadingFormat] = useState("");

  function resetAll() {
    setSelectedFile(null);
    setUploading(false);
    setUploadProgress(0);
    setUploadData(null);
    setSelectedColumn("");
    setColumnCounts(null);
    setEditedReviews([]);
    setAnalyzing(false);
    setAnalysisResult(null);
    setError("");
    setSearchQuery("");
    setSentimentFilter("all");
    setStatusFilter("all");
    setCurrentPage(1);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  }

  async function handleFileSelected(file) {
    if (!file) return;
    setError("");
    setAnalysisResult(null);

    const ext = getFileExtension(file.name);
    if (!ALLOWED_EXTENSIONS.includes(ext)) {
      setError(
        `Unsupported file format "${ext || "unknown"}". Please upload a .csv, .xlsx, or .pdf file.`
      );
      return;
    }

    if (file.size === 0) {
      setError("The selected file is empty (0 bytes).");
      return;
    }

    if (file.size > MAX_FILE_SIZE_BYTES) {
      setError("File size exceeds the 15 MB limit.");
      return;
    }

    setSelectedFile(file);
    setUploading(true);
    setUploadProgress(0);
    setUploadData(null);

    const formData = new FormData();
    formData.append("file", file);

    try {
      const response = await api.post("/bulk-upload", formData, {
        headers: { "Content-Type": "multipart/form-data" },
        timeout: 60000,
        onUploadProgress: (progressEvent) => {
          if (progressEvent.total) {
            const pct = Math.round(
              (progressEvent.loaded * 100) / progressEvent.total
            );
            setUploadProgress(pct);
          }
        },
      });

      const data = response.data;
      setUploadData(data);
      setUploadProgress(100);

      if (data.file_type === "pdf") {
        setEditedReviews(data.extracted_reviews || []);
        setColumnCounts(data.summary_counts);
      } else {
        setSelectedColumn(data.suggested_column || "");
        setColumnCounts(data.summary_counts);
      }
    } catch (err) {
      setSelectedFile(null);
      setUploadData(null);
      setError(
        err.response?.data?.detail ||
          "Failed to upload or parse the file. Ensure FastAPI is running and the file is valid."
      );
    } finally {
      setUploading(false);
    }
  }

  async function handleColumnChange(newCol) {
    setSelectedColumn(newCol);
    setError("");
    if (!uploadData || !newCol) {
      setColumnCounts(null);
      return;
    }

    try {
      const res = await api.get(
        `/bulk-upload/${uploadData.upload_id}/column-stats`,
        { params: { column: newCol } }
      );
      setColumnCounts(res.data.summary_counts);
    } catch (err) {
      setError(
        err.response?.data?.detail || "Unable to inspect selected column."
      );
    }
  }

  function handleReviewTextEdit(index, newText) {
    setEditedReviews((prev) =>
      prev.map((item, idx) => (idx === index ? { ...item, text: newText } : item))
    );
  }

  function handleDeletePdfReview(index) {
    setEditedReviews((prev) => prev.filter((_, idx) => idx !== index));
  }

  function handleAddPdfReview() {
    setEditedReviews((prev) => [
      ...prev,
      {
        id: prev.length + 1,
        page: 1,
        extraction_method: "manual",
        text: "",
      },
    ]);
  }

  async function handleAnalyze() {
    if (!uploadData || analyzing) return;

    if (uploadData.file_type !== "pdf" && !selectedColumn) {
      setError("Please select the column containing review text.");
      return;
    }

    if (uploadData.file_type === "pdf" && editedReviews.length === 0) {
      setError("Please keep or add at least one review to analyze.");
      return;
    }

    setAnalyzing(true);
    setError("");
    setCurrentPage(1);

    try {
      const payload =
        uploadData.file_type === "pdf"
          ? {
              upload_id: uploadData.upload_id,
              edited_reviews: editedReviews,
            }
          : {
              upload_id: uploadData.upload_id,
              review_column: selectedColumn,
            };

      const response = await api.post("/bulk-analyze", payload, {
        timeout: 120000,
      });
      setAnalysisResult(response.data);
    } catch (err) {
      setError(
        err.response?.data?.detail ||
          "Bulk analysis failed. Please check the backend connection and try again."
      );
    } finally {
      setAnalyzing(false);
    }
  }

  async function handleDownload(format) {
    if (!analysisResult || downloadingFormat) return;
    setDownloadingFormat(format);
    setError("");

    try {
      const response = await api.get(
        `/bulk-download/${analysisResult.analysis_id}`,
        {
          params: { format },
          responseType: "blob",
          timeout: 60000,
        }
      );

      const baseName = analysisResult.filename.replace(/\.[^.]+$/, "");
      const ext = format === "pdf" ? "pdf" : format === "xlsx" ? "xlsx" : "csv";
      const suffix = format === "pdf" ? "sentiment_report" : "sentiment_results";
      const url = window.URL.createObjectURL(new Blob([response.data]));
      const link = document.createElement("a");
      link.href = url;
      link.setAttribute("download", `${baseName}_${suffix}.${ext}`);
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
    } catch {
      setError(`Failed to download ${format.toUpperCase()} export.`);
    } finally {
      setDownloadingFormat("");
    }
  }

  const filteredResults = useMemo(() => {
    if (!analysisResult?.results) return [];
    const q = searchQuery.trim().toLowerCase();

    return analysisResult.results.filter((row) => {
      if (q) {
        const matchesOrig = (row.original_review || "").toLowerCase().includes(q);
        const matchesClean = (row.cleaned_review || "").toLowerCase().includes(q);
        if (!matchesOrig && !matchesClean) return false;
      }
      if (sentimentFilter === "positive" && row.predicted_sentiment !== "Positive") {
        return false;
      }
      if (sentimentFilter === "negative" && row.predicted_sentiment !== "Negative") {
        return false;
      }
      if (statusFilter === "analyzed" && row.status !== "Analyzed") {
        return false;
      }
      if (statusFilter === "skipped" && row.status === "Analyzed") {
        return false;
      }
      return true;
    });
  }, [analysisResult, searchQuery, sentimentFilter, statusFilter]);

  const totalPages = Math.max(1, Math.ceil(filteredResults.length / PAGE_SIZE));
  const safePage = Math.min(currentPage, totalPages);
  const paginatedRows = filteredResults.slice(
    (safePage - 1) * PAGE_SIZE,
    safePage * PAGE_SIZE
  );

  const summary = analysisResult?.summary;
  const pieData = summary
    ? [
        { name: "Positive", value: summary.positive_count },
        { name: "Negative", value: summary.negative_count },
      ].filter((d) => d.value > 0)
    : [];

  const barData = summary
    ? [
        { name: "Positive", count: summary.positive_count },
        { name: "Negative", count: summary.negative_count },
        { name: "Skipped / Invalid", count: summary.skipped_or_invalid },
      ]
    : [];

  return (
    <div className="bulk-page">
      <div className="welcome-section page-heading">
        <div>
          <span className="eyebrow">BATCH PROCESSING</span>
          <h1>Bulk Review Analysis</h1>
          <p>
            Upload CSV, Excel, or PDF files containing customer product reviews
            to run automated sentiment predictions, inspect distributions, and
            export structured reports.
          </p>
        </div>
      </div>

      {error && (
        <div className="bulk-alert error" role="alert">
          <AlertCircle size={18} />
          <span>{error}</span>
        </div>
      )}

      {/* A. File Upload Section */}
      <section className="panel bulk-section">
        <div className="panel-heading">
          <div>
            <h2>1. Upload Review File</h2>
            <p>
              Supported formats: CSV (.csv), Excel (.xlsx), and PDF (.pdf —
              text-based or scanned with OCR). Max 15 MB / 5,000 records.
            </p>
          </div>
          {uploadData && (
            <button
              type="button"
              className="secondary-button"
              onClick={resetAll}
              disabled={uploading || analyzing}
            >
              <Trash2 size={15} />
              Remove File
            </button>
          )}
        </div>

        <div
          className={`dropzone ${dragActive ? "drag-active" : ""} ${
            uploading ? "uploading" : ""
          }`}
          onDragOver={(e) => {
            e.preventDefault();
            setDragActive(true);
          }}
          onDragLeave={() => setDragActive(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragActive(false);
            const dropped = e.dataTransfer.files?.[0];
            if (dropped) handleFileSelected(dropped);
          }}
        >
          <input
            ref={fileInputRef}
            type="file"
            accept=".csv,.xlsx,.pdf"
            className="hidden-file-input"
            onChange={(e) => handleFileSelected(e.target.files?.[0])}
          />

          <div className="dropzone-icon">
            {uploading ? (
              <LoaderCircle size={26} className="spin" />
            ) : (
              <UploadCloud size={26} />
            )}
          </div>

          <div className="dropzone-text">
            <strong>
              {uploading
                ? `Uploading & parsing file (${uploadProgress}%)...`
                : "Drag & drop your review file here"}
            </strong>
            <span>or browse from your computer (.csv, .xlsx, .pdf)</span>
          </div>

          <button
            type="button"
            className="primary-button"
            onClick={() => fileInputRef.current?.click()}
            disabled={uploading || analyzing}
          >
            <FileSpreadsheet size={16} />
            Browse Files
          </button>

          {uploading && (
            <div className="upload-progress-track">
              <div
                className="upload-progress-fill"
                style={{ width: `${uploadProgress}%` }}
              />
            </div>
          )}
        </div>

        {selectedFile && uploadData && (
          <div className="file-meta-bar">
            <div className="file-meta-info">
              <FileText size={18} className="file-meta-icon" />
              <div>
                <strong>{uploadData.filename}</strong>
                <span>
                  {formatFileSize(uploadData.file_size_bytes)} &bull;{" "}
                  {uploadData.file_type.toUpperCase()} &bull;{" "}
                  {uploadData.total_records} records detected
                </span>
              </div>
            </div>
            <span className="subtle-tag">Ready for configuration</span>
          </div>
        )}
      </section>

      {/* B. Dataset Preview / PDF Extraction Review */}
      {uploadData && (
        <section className="panel bulk-section">
          <div className="panel-heading">
            <div>
              <h2>
                2.{" "}
                {uploadData.file_type === "pdf"
                  ? "Extracted PDF Reviews Preview & Correction"
                  : "Dataset Preview & Column Selection"}
              </h2>
              <p>
                {uploadData.file_type === "pdf"
                  ? `Extracted ${editedReviews.length} review segments across ${uploadData.pdf_info?.page_count || 1} page(s) (${uploadData.pdf_info?.text_pages || 0} text, ${uploadData.pdf_info?.ocr_pages || 0} OCR). You can edit or remove segments before analysis.`
                  : "Confirm the column containing customer review text. Original columns and row order will be preserved."}
              </p>
            </div>
          </div>

          {uploadData.file_type !== "pdf" ? (
            <>
              <div className="column-selector-row">
                <div className="column-select-group">
                  <label htmlFor="review-column-select">
                    Review Text Column
                    {uploadData.ambiguous_column && (
                      <span className="ambiguous-badge">
                        Selection needed / ambiguous
                      </span>
                    )}
                  </label>
                  <select
                    id="review-column-select"
                    value={selectedColumn}
                    onChange={(e) => handleColumnChange(e.target.value)}
                    disabled={analyzing}
                  >
                    <option value="">-- Select review column --</option>
                    {uploadData.columns.map((col) => (
                      <option key={col} value={col}>
                        {col}
                        {col === uploadData.suggested_column
                          ? " (Auto-detected)"
                          : ""}
                      </option>
                    ))}
                  </select>
                </div>

                {columnCounts && (
                  <div className="preview-counts-grid">
                    <div className="mini-stat">
                      <span>Total Rows</span>
                      <strong>{columnCounts.total_records}</strong>
                    </div>
                    <div className="mini-stat good">
                      <span>Valid Reviews</span>
                      <strong>{columnCounts.valid_reviews}</strong>
                    </div>
                    <div className="mini-stat warn">
                      <span>Missing / Empty</span>
                      <strong>{columnCounts.missing_or_empty}</strong>
                    </div>
                    <div className="mini-stat warn">
                      <span>No Usable Text</span>
                      <strong>{columnCounts.invalid_no_text}</strong>
                    </div>
                    <div className="mini-stat">
                      <span>Duplicates</span>
                      <strong>{columnCounts.duplicate_reviews}</strong>
                    </div>
                  </div>
                )}
              </div>

              {uploadData.preview_rows?.length > 0 && (
                <div className="bulk-table-wrap">
                  <table className="bulk-table">
                    <thead>
                      <tr>
                        <th>#</th>
                        {uploadData.columns.map((col) => (
                          <th
                            key={col}
                            className={
                              col === selectedColumn ? "selected-col-header" : ""
                            }
                          >
                            {col}
                          </th>
                        ))}
                      </tr>
                    </thead>
                    <tbody>
                      {uploadData.preview_rows.map((row, idx) => (
                        <tr key={idx}>
                          <td>{idx + 1}</td>
                          {uploadData.columns.map((col) => (
                            <td key={col} className="preview-cell">
                              {row[col] !== "" && row[col] !== null
                                ? String(row[col])
                                : "—"}
                            </td>
                          ))}
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          ) : (
            <>
              <div className="pdf-toolbar">
                <span className="subtle-tag">
                  {editedReviews.length} review(s) queued
                </span>
                <button
                  type="button"
                  className="secondary-button"
                  onClick={handleAddPdfReview}
                  disabled={analyzing}
                >
                  <Plus size={15} />
                  Add Review Segment
                </button>
              </div>
              <div className="pdf-review-list">
                {editedReviews.map((item, idx) => (
                  <div key={idx} className="pdf-review-item">
                    <div className="pdf-review-meta">
                      <span>
                        Review #{idx + 1} &bull; Page {item.page}
                      </span>
                      <span className="method-pill">
                        {item.extraction_method.toUpperCase()}
                      </span>
                      <button
                        type="button"
                        className="icon-delete-btn"
                        aria-label={`Remove review ${idx + 1}`}
                        onClick={() => handleDeletePdfReview(idx)}
                        disabled={analyzing}
                      >
                        <Trash2 size={14} />
                      </button>
                    </div>
                    <textarea
                      rows={2}
                      value={item.text}
                      onChange={(e) =>
                        handleReviewTextEdit(idx, e.target.value)
                      }
                      disabled={analyzing}
                      placeholder="Review text..."
                    />
                  </div>
                ))}
              </div>
            </>
          )}

          {/* C. Analysis Controls */}
          <div className="analysis-actions-bar">
            <div className="analysis-hint">
              <Info size={16} />
              <span>
                Uses the existing TF-IDF vectorizer and Logistic Regression
                classifier. Confidence reflects predicted class probability, not
                guaranteed accuracy.
              </span>
            </div>
            <button
              type="button"
              className="primary-button analyze-btn"
              onClick={handleAnalyze}
              disabled={
                analyzing ||
                uploading ||
                (uploadData.file_type !== "pdf" && !selectedColumn) ||
                (uploadData.file_type === "pdf" && editedReviews.length === 0)
              }
            >
              {analyzing ? (
                <>
                  <LoaderCircle size={17} className="spin" />
                  Analyzing Reviews...
                </>
              ) : (
                <>
                  <Play size={16} />
                  Analyze Reviews
                </>
              )}
            </button>
          </div>
        </section>
      )}

      {/* D, E, F, G: Results Dashboard, Charts, Table, Downloads */}
      {analysisResult && summary && (
        <>
          <div className="bulk-results-header">
            <div>
              <h2>Analysis Results</h2>
              <p>
                File: <strong>{analysisResult.filename}</strong> &bull; Status:{" "}
                <strong>{summary.processing_status}</strong>
              </p>
            </div>
            <div className="download-group">
              <button
                type="button"
                className="secondary-button"
                onClick={() => handleDownload("csv")}
                disabled={!!downloadingFormat}
              >
                <Download size={15} />
                {downloadingFormat === "csv" ? "Exporting..." : "Download CSV"}
              </button>
              <button
                type="button"
                className="secondary-button"
                onClick={() => handleDownload("xlsx")}
                disabled={!!downloadingFormat}
              >
                <Download size={15} />
                {downloadingFormat === "xlsx"
                  ? "Exporting..."
                  : "Download Excel"}
              </button>
              <button
                type="button"
                className="primary-button"
                onClick={() => handleDownload("pdf")}
                disabled={!!downloadingFormat}
              >
                <Download size={15} />
                {downloadingFormat === "pdf"
                  ? "Generating..."
                  : "Download PDF Report"}
              </button>
            </div>
          </div>

          <div className="stats-grid">
            <div className="stat-card">
              <div className="stat-icon blue">
                <MessageSquare />
              </div>
              <div className="stat-label">Total Uploaded Records</div>
              <div className="stat-value">{summary.total_records}</div>
              <div className="stat-note">
                {summary.valid_analyzed} analyzed &bull;{" "}
                {summary.skipped_or_invalid} skipped
              </div>
            </div>

            <div className="stat-card">
              <div className="stat-icon green">
                <TrendingUp />
              </div>
              <div className="stat-label">Positive Reviews</div>
              <div className="stat-value">{summary.positive_count}</div>
              <div className="stat-note">
                {summary.positive_percentage}% of analyzed reviews
              </div>
            </div>

            <div className="stat-card">
              <div className="stat-icon red">
                <TrendingDown />
              </div>
              <div className="stat-label">Negative Reviews</div>
              <div className="stat-value">{summary.negative_count}</div>
              <div className="stat-note">
                {summary.negative_percentage}% of analyzed reviews
              </div>
            </div>

            <div className="stat-card">
              <div className="stat-icon purple">
                <CheckCircle2 />
              </div>
              <div className="stat-label">Avg. Prediction Confidence</div>
              <div className="stat-value">{summary.average_confidence}%</div>
              <div className="stat-note">
                {summary.duplicate_count} duplicate(s) retained
              </div>
            </div>
          </div>

          <div className="info-banner bulk-disclaimer">
            <div className="info-icon">
              <ShieldAlert size={19} />
            </div>
            <div>
              <strong>Uploaded Dataset Predictions vs. Model Accuracy</strong>
              <p>
                These percentages summarize predictions on your uploaded file
                and are not model evaluation accuracy metrics (see Model
                Performance for test-set evaluation metrics).
              </p>
            </div>
          </div>

          {/* E. Recharts Visualizations */}
          <div className="bulk-charts-grid">
            <section className="panel">
              <div className="panel-heading">
                <div>
                  <h2>Positive vs Negative Share</h2>
                  <p>Sentiment ratio across valid analyzed reviews</p>
                </div>
                <span className="subtle-tag">{summary.valid_analyzed} valid</span>
              </div>
              {pieData.length > 0 ? (
                <ResponsiveContainer width="100%" height={260}>
                  <PieChart>
                    <Pie
                      data={pieData}
                      dataKey="value"
                      nameKey="name"
                      innerRadius={60}
                      outerRadius={92}
                      paddingAngle={4}
                    >
                      {pieData.map((entry) => (
                        <Cell
                          key={entry.name}
                          fill={
                            entry.name === "Positive"
                              ? SENTIMENT_COLORS[0]
                              : SENTIMENT_COLORS[1]
                          }
                        />
                      ))}
                    </Pie>
                    <Tooltip />
                    <Legend />
                  </PieChart>
                </ResponsiveContainer>
              ) : (
                <div className="bulk-empty-chart">No valid predictions to chart.</div>
              )}
            </section>

            <section className="panel">
              <div className="panel-heading">
                <div>
                  <h2>Record Breakdown</h2>
                  <p>Positive, negative, and skipped/invalid counts</p>
                </div>
                <BarChart3 size={18} className="muted-icon" />
              </div>
              <ResponsiveContainer width="100%" height={260}>
                <BarChart data={barData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#eef0f6" />
                  <XAxis dataKey="name" tick={{ fontSize: 12 }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
                  <Tooltip />
                  <Bar dataKey="count" fill="#5669dc" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </section>

            <section className="panel bulk-chart-full">
              <div className="panel-heading">
                <div>
                  <h2>Confidence Distribution</h2>
                  <p>
                    Distribution of model class-probability confidence across
                    analyzed reviews
                  </p>
                </div>
              </div>
              <ResponsiveContainer width="100%" height={240}>
                <BarChart data={summary.confidence_distribution}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#eef0f6" />
                  <XAxis dataKey="range" tick={{ fontSize: 12 }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 12 }} />
                  <Tooltip />
                  <Bar dataKey="count" fill="#8b66c7" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </section>
          </div>

          {/* F. Results Table */}
          <section className="panel bulk-section">
            <div className="panel-heading">
              <div>
                <h2>Detailed Prediction Results</h2>
                <p>
                  Showing {paginatedRows.length} of {filteredResults.length}{" "}
                  matching record(s)
                </p>
              </div>
            </div>

            <div className="table-controls">
              <div className="search-box">
                <Search size={15} />
                <input
                  type="text"
                  placeholder="Search original or cleaned review..."
                  value={searchQuery}
                  onChange={(e) => {
                    setSearchQuery(e.target.value);
                    setCurrentPage(1);
                  }}
                />
              </div>

              <select
                value={sentimentFilter}
                onChange={(e) => {
                  setSentimentFilter(e.target.value);
                  setCurrentPage(1);
                }}
              >
                <option value="all">All Sentiments</option>
                <option value="positive">Positive Only</option>
                <option value="negative">Negative Only</option>
              </select>

              <select
                value={statusFilter}
                onChange={(e) => {
                  setStatusFilter(e.target.value);
                  setCurrentPage(1);
                }}
              >
                <option value="all">All Statuses</option>
                <option value="analyzed">Analyzed</option>
                <option value="skipped">Skipped / Failed</option>
              </select>
            </div>

            <div className="bulk-table-wrap">
              <table className="bulk-table results-table">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>Original Review</th>
                    <th>Preprocessed Review</th>
                    <th>Predicted Sentiment</th>
                    <th>Confidence</th>
                    <th>Record Status</th>
                  </tr>
                </thead>
                <tbody>
                  {paginatedRows.length > 0 ? (
                    paginatedRows.map((row) => (
                      <tr key={row.row_index}>
                        <td>{row.row_index}</td>
                        <td className="review-text-cell">
                          {row.original_review || "—"}
                        </td>
                        <td className="review-text-cell muted">
                          {row.cleaned_review || "—"}
                        </td>
                        <td>
                          {row.predicted_sentiment ? (
                            <span
                              className={`sentiment-pill ${row.predicted_sentiment.toLowerCase()}`}
                            >
                              {row.predicted_sentiment}
                            </span>
                          ) : (
                            "—"
                          )}
                        </td>
                        <td>
                          {row.confidence !== null && row.confidence !== undefined
                            ? `${row.confidence}%`
                            : "—"}
                        </td>
                        <td>
                          <span
                            className={`status-pill ${
                              row.status === "Analyzed" ? "ok" : "skipped"
                            }`}
                          >
                            {row.status}
                          </span>
                          {row.is_duplicate && (
                            <span className="dup-pill">Duplicate</span>
                          )}
                        </td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td colSpan={6} className="empty-table-row">
                        No records match your current search or filter criteria.
                      </td>
                    </tr>
                  )}
                </tbody>
              </table>
            </div>

            {totalPages > 1 && (
              <div className="pagination-bar">
                <span>
                  Page {safePage} of {totalPages}
                </span>
                <div className="pagination-buttons">
                  <button
                    type="button"
                    className="secondary-button"
                    disabled={safePage <= 1}
                    onClick={() => setCurrentPage((p) => Math.max(1, p - 1))}
                  >
                    <ChevronLeft size={15} />
                    Previous
                  </button>
                  <button
                    type="button"
                    className="secondary-button"
                    disabled={safePage >= totalPages}
                    onClick={() =>
                      setCurrentPage((p) => Math.min(totalPages, p + 1))
                    }
                  >
                    Next
                    <ChevronRight size={15} />
                  </button>
                </div>
              </div>
            )}
          </section>
        </>
      )}
    </div>
  );
}
