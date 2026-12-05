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
  Clock,
  AlertTriangle,
  Download,
  Search,
  ChevronLeft,
  ChevronRight,
  Plus,
  Bot,
  Package,
  Tag,
  Star,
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

const ALLOWED_EXTENSIONS = [".csv", ".pdf"];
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

function getStageBadgeClass(status) {
  const s = (status || "").toLowerCase();
  if (s === "completed") return "completed";
  if (s === "processing") return "processing";
  if (s === "partially completed") return "partial";
  if (s === "failed") return "failed";
  return "pending";
}

export default function BulkReviewAnalysis({ api, onBulkAnalysisComplete }) {
  const fileInputRef = useRef(null);

  // Step 1: Upload state
  const [dragActive, setDragActive] = useState(false);
  const [selectedFile, setSelectedFile] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [uploadData, setUploadData] = useState(null);

  // Step 2: Column mapping (CSV) or editable extraction (PDF)
  const [colMapping, setColMapping] = useState({
    review_column: "",
    product_column: "",
    product_id_column: "",
    description_column: "",
    price_column: "",
    rating_column: "",
  });
  const [editedProducts, setEditedProducts] = useState([]);
  const [editedReviews, setEditedReviews] = useState([]);

  // Step 3 & 4: Agent structured preview state
  const [stages, setStages] = useState([]);
  const [extractingPreview, setExtractingPreview] = useState(false);
  const [structuredPreview, setStructuredPreview] = useState(null);
  const [previewPage, setPreviewPage] = useState(1);

  // Step 5 & 6: Final ML analysis & results state
  const [analyzing, setAnalyzing] = useState(false);
  const [analysisResult, setAnalysisResult] = useState(null);
  const [selectedProductName, setSelectedProductName] = useState("ALL");
  const [searchQuery, setSearchQuery] = useState("");
  const [sentimentFilter, setSentimentFilter] = useState("all");
  const [statusFilter, setStatusFilter] = useState("all");
  const [currentPage, setCurrentPage] = useState(1);
  const [downloadingFormat, setDownloadingFormat] = useState("");
  const [error, setError] = useState("");

  function resetAll() {
    setSelectedFile(null);
    setUploading(false);
    setUploadProgress(0);
    setUploadData(null);
    setColMapping({
      review_column: "",
      product_column: "",
      product_id_column: "",
      description_column: "",
      price_column: "",
      rating_column: "",
    });
    setEditedProducts([]);
    setEditedReviews([]);
    setStages([]);
    setExtractingPreview(false);
    setStructuredPreview(null);
    setPreviewPage(1);
    setAnalyzing(false);
    setAnalysisResult(null);
    setSelectedProductName("ALL");
    setSearchQuery("");
    setSentimentFilter("all");
    setStatusFilter("all");
    setCurrentPage(1);
    setError("");
    if (fileInputRef.current) fileInputRef.current.value = "";
  }

  // Step 1: Upload CSV or PDF
  async function handleFileSelected(file) {
    if (!file) return;
    setError("");
    setStructuredPreview(null);
    setAnalysisResult(null);

    const ext = getFileExtension(file.name);
    if (!ALLOWED_EXTENSIONS.includes(ext)) {
      setError(
        `Unsupported file format "${ext || "unknown"}". Please upload a .csv or .pdf file.`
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
      const response = await api.post("/agent/upload", formData, {
        headers: { "Content-Type": "multipart/form-data" },
        timeout: 60000,
        onUploadProgress: (evt) => {
          if (evt.total) {
            setUploadProgress(Math.round((evt.loaded * 100) / evt.total));
          }
        },
      });

      const data = response.data;
      setUploadData(data);
      setUploadProgress(100);
      setStages(data.stages || []);

      if (data.file_type === "csv" && data.detected_columns) {
        const dc = data.detected_columns;
        setColMapping({
          review_column: dc.suggested_review_column || "",
          product_column: dc.suggested_product_column || "",
          product_id_column: dc.suggested_product_id_column || "",
          description_column: dc.suggested_description_column || "",
          price_column: dc.price_column || "",
          rating_column: dc.rating_column || "",
        });
      } else if (data.file_type === "pdf" && data.pdf_preview) {
        setEditedProducts(data.pdf_preview.products || []);
        setEditedReviews(data.pdf_preview.reviews || []);
      }
    } catch (err) {
      setSelectedFile(null);
      setUploadData(null);
      setError(
        err.response?.data?.detail ||
          "Failed to upload or parse file. Check that FastAPI is running."
      );
    } finally {
      setUploading(false);
    }
  }

  // Step 3: Run Product Intelligence Agent -> Step 4 structured preview
  async function handleRunAgentExtraction() {
    if (!uploadData || extractingPreview) return;
    if (uploadData.file_type === "csv" && !colMapping.review_column) {
      setError("Please select the Review Text column before running the agent.");
      return;
    }

    setExtractingPreview(true);
    setError("");
    setAnalysisResult(null);
    setPreviewPage(1);

    try {
      const payload =
        uploadData.file_type === "csv"
          ? {
              upload_id: uploadData.upload_id,
              review_column: colMapping.review_column,
              product_column: colMapping.product_column || null,
              product_id_column: colMapping.product_id_column || null,
              description_column: colMapping.description_column || null,
              price_column: colMapping.price_column || null,
              rating_column: colMapping.rating_column || null,
            }
          : {
              upload_id: uploadData.upload_id,
              edited_products: editedProducts,
              edited_reviews: editedReviews,
            };

      const res = await api.post("/agent/preview", payload, { timeout: 60000 });
      setStructuredPreview(res.data);
      setStages(res.data.stages || []);
    } catch (err) {
      setError(
        err.response?.data?.detail ||
          "Product Intelligence Agent extraction failed."
      );
    } finally {
      setExtractingPreview(false);
    }
  }

  // Step 5: Analyse Extracted Reviews (existing clean_text + TF-IDF + Logistic Regression)
  async function handleAnalyseExtractedReviews() {
    if (!uploadData || analyzing) return;
    setAnalyzing(true);
    setError("");
    setCurrentPage(1);

    setStages((prev) =>
      prev.map((s) => {
        if (s.id === "sentiment_prediction") return { ...s, status: "Processing" };
        if (s.id === "report_generation") return { ...s, status: "Pending" };
        return s;
      })
    );

    try {
      const payload =
        uploadData.file_type === "csv"
          ? {
              upload_id: uploadData.upload_id,
              review_column: colMapping.review_column,
              product_column: colMapping.product_column || null,
              product_id_column: colMapping.product_id_column || null,
              description_column: colMapping.description_column || null,
              price_column: colMapping.price_column || null,
              rating_column: colMapping.rating_column || null,
            }
          : {
              upload_id: uploadData.upload_id,
              edited_products: editedProducts,
              edited_reviews: editedReviews,
            };

      const res = await api.post("/agent/analyze", payload, { timeout: 120000 });
      setAnalysisResult(res.data);
      setStages(res.data.stages || []);
      setSelectedProductName("ALL");
      if (onBulkAnalysisComplete) {
        onBulkAnalysisComplete(res.data);
      }
    } catch (err) {
      setStages((prev) =>
        prev.map((s) =>
          s.status === "Processing" || s.id === "report_generation"
            ? { ...s, status: "Failed" }
            : s
        )
      );
      setError(
        err.response?.data?.detail ||
          "Sentiment analysis failed. Please check the backend connection."
      );
    } finally {
      setAnalyzing(false);
    }
  }

  // Step 7: Download Reports
  async function handleDownload(format) {
    if (!analysisResult || downloadingFormat) return;
    setDownloadingFormat(format);
    setError("");
    try {
      const response = await api.get(
        `/agent/download/${analysisResult.analysis_id}`,
        {
          params: { format },
          responseType: "blob",
          timeout: 60000,
        }
      );
      const base = analysisResult.filename.replace(/\.[^.]+$/, "");
      const names = {
        pdf: `${base}_intelligence_report.pdf`,
        products_csv: `${base}_product_intelligence.csv`,
        predictions_csv: `${base}_review_predictions.csv`,
        xlsx: `${base}_intelligence_report.xlsx`,
      };
      const url = window.URL.createObjectURL(new Blob([response.data]));
      const link = document.createElement("a");
      link.href = url;
      link.setAttribute("download", names[format] || `${base}_report.${format}`);
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
    } catch {
      setError(`Failed to download ${format} report.`);
    } finally {
      setDownloadingFormat("");
    }
  }

  // Preview pagination
  const previewRows = structuredPreview?.structured_rows || [];
  const totalPreviewPages = Math.max(1, Math.ceil(previewRows.length / PAGE_SIZE));
  const safePreviewPage = Math.min(previewPage, totalPreviewPages);
  const paginatedPreviewRows = previewRows.slice(
    (safePreviewPage - 1) * PAGE_SIZE,
    safePreviewPage * PAGE_SIZE
  );

  // Selected product details & filtered results
  const selectedProduct = useMemo(() => {
    if (!analysisResult?.products?.length || selectedProductName === "ALL") {
      return null;
    }
    return (
      analysisResult.products.find(
        (p) => p.product_name === selectedProductName
      ) || null
    );
  }, [analysisResult, selectedProductName]);

  const filteredResults = useMemo(() => {
    if (!analysisResult?.reviews) return [];
    const q = searchQuery.trim().toLowerCase();
    return analysisResult.reviews.filter((row) => {
      if (selectedProductName !== "ALL" && row.product_name !== selectedProductName) {
        return false;
      }
      if (q) {
        const mOrig = (row.original_review || "").toLowerCase().includes(q);
        const mClean = (row.cleaned_review || "").toLowerCase().includes(q);
        const mProd = (row.product_name || "").toLowerCase().includes(q);
        if (!mOrig && !mClean && !mProd) return false;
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
  }, [analysisResult, selectedProductName, searchQuery, sentimentFilter, statusFilter]);

  const totalPages = Math.max(1, Math.ceil(filteredResults.length / PAGE_SIZE));
  const safePage = Math.min(currentPage, totalPages);
  const paginatedResults = filteredResults.slice(
    (safePage - 1) * PAGE_SIZE,
    safePage * PAGE_SIZE
  );

  const dashboard = analysisResult?.dashboard;
  const skippedTotal = dashboard
    ? dashboard.total_extracted_reviews - dashboard.valid_reviews
    : 0;

  const pieData = dashboard
    ? [
        { name: "Positive", value: dashboard.total_positive },
        { name: "Negative", value: dashboard.total_negative },
      ].filter((d) => d.value > 0)
    : [];

  const productBarData = (analysisResult?.products || []).slice(0, 10).map((p) => ({
    name:
      p.product_name.length > 18
        ? `${p.product_name.slice(0, 18)}...`
        : p.product_name,
    Positive: p.positive_reviews,
    Negative: p.negative_reviews,
  }));

  return (
    <div className="bulk-page">
      <div className="welcome-section page-heading">
        <div>
          <span className="eyebrow">BULK & PRODUCT INTELLIGENCE</span>
          <h1>Bulk Review Analysis</h1>
          <p>
            Upload CSV or PDF files, run the integrated Product Intelligence
            Agent to extract products, prices, ratings, and reviews, and analyse
            sentiment using the trained ML pipeline.
          </p>
        </div>
      </div>

      {error && (
        <div className="bulk-alert error" role="alert">
          <AlertCircle size={18} />
          <span>{error}</span>
        </div>
      )}

      {/* Step 1: Upload File */}
      <section className="panel bulk-section">
        <div className="panel-heading">
          <div>
            <h2>Step 1: Upload Review File</h2>
            <p>
              Supported formats: CSV (.csv) and PDF (.pdf — text-based or
              scanned with OCR). Max 15 MB / 5,000 records.
            </p>
          </div>
          {uploadData && (
            <button
              type="button"
              className="secondary-button"
              onClick={resetAll}
              disabled={uploading || extractingPreview || analyzing}
            >
              <Trash2 size={15} />
              Remove File
            </button>
          )}
        </div>

        <div
          className={`dropzone ${dragActive ? "drag-active" : ""}`}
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
            accept=".csv,.pdf"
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
                ? `Uploading & reading file (${uploadProgress}%)...`
                : "Drag & drop your CSV or PDF file here"}
            </strong>
            <span>or browse from your computer (.csv, .pdf)</span>
          </div>

          <button
            type="button"
            className="primary-button"
            onClick={() => fileInputRef.current?.click()}
            disabled={uploading || extractingPreview || analyzing}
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
                  {uploadData.total_records} record(s) found
                </span>
              </div>
            </div>
            <span className="subtle-tag">Uploaded — ready for inspection</span>
          </div>
        )}
      </section>

      {/* Step 2 & Step 3: Display Uploaded Dataset + Run Product Intelligence Agent */}
      {uploadData && (
        <section className="panel bulk-section">
          <div className="panel-heading">
            <div>
              <h2>Step 2 &amp; 3: Inspect Uploaded Data &amp; Run Product Intelligence Agent</h2>
              <p>
                {uploadData.file_type === "csv"
                  ? "Inspect the original CSV records and verify the detected Product, Price, Rating, and Review columns."
                  : `Extracted ${editedReviews.length} review segment(s) across ${uploadData.pdf_preview?.pdf_info?.page_count || 1} PDF page(s).`}
              </p>
            </div>
          </div>

          {uploadData.file_type === "csv" ? (
            <>
              <div className="csv-mapping-grid">
                {[
                  { key: "review_column", label: "Review Text Column *" },
                  { key: "product_column", label: "Product Name Column" },
                  { key: "product_id_column", label: "Product ID / ASIN" },
                  { key: "description_column", label: "Product Description" },
                  { key: "price_column", label: "Price Column" },
                  { key: "rating_column", label: "Customer Rating Column" },
                ].map((field) => (
                  <div key={field.key} className="mapping-field">
                    <label>{field.label}</label>
                    <select
                      value={colMapping[field.key]}
                      onChange={(e) => {
                        setColMapping((prev) => ({
                          ...prev,
                          [field.key]: e.target.value,
                        }));
                        setStructuredPreview(null);
                      }}
                      disabled={extractingPreview || analyzing}
                    >
                      <option value="">Not available / None</option>
                      {uploadData.columns.map((col) => (
                        <option key={col} value={col}>
                          {col}
                        </option>
                      ))}
                    </select>
                  </div>
                ))}
              </div>

              {uploadData.preview_rows?.length > 0 && (
                <div className="bulk-table-wrap">
                  <table className="bulk-table">
                    <thead>
                      <tr>
                        <th>Row</th>
                        {uploadData.columns.map((col) => (
                          <th
                            key={col}
                            className={
                              col === colMapping.review_column
                                ? "selected-col-header"
                                : ""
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
            <div className="pdf-preview-split">
              <div>
                <h3 className="sub-section-title">
                  Extracted Product Sections ({editedProducts.length})
                </h3>
                <div className="pdf-products-edit-list">
                  {editedProducts.map((prod, idx) => (
                    <div key={idx} className="pdf-edit-card">
                      <div className="pdf-edit-header">
                        <span>
                          Section #{idx + 1} &bull; Page(s):{" "}
                          {(prod.pages || [1]).join(", ")}
                        </span>
                        <span className="method-pill">
                          {prod.price_extraction_status}
                        </span>
                      </div>
                      <div className="pdf-edit-fields">
                        <input
                          type="text"
                          value={prod.product_name}
                          onChange={(e) =>
                            setEditedProducts((prev) =>
                              prev.map((p, i) =>
                                i === idx ? { ...p, product_name: e.target.value } : p
                              )
                            )
                          }
                          placeholder="Product Name"
                        />
                        <input
                          type="text"
                          value={prod.price}
                          onChange={(e) =>
                            setEditedProducts((prev) =>
                              prev.map((p, i) =>
                                i === idx ? { ...p, price: e.target.value } : p
                              )
                            )
                          }
                          placeholder="Price"
                        />
                        <input
                          type="text"
                          value={prod.rating}
                          onChange={(e) =>
                            setEditedProducts((prev) =>
                              prev.map((p, i) =>
                                i === idx ? { ...p, rating: e.target.value } : p
                              )
                            )
                          }
                          placeholder="Customer Rating"
                        />
                      </div>
                    </div>
                  ))}
                </div>
              </div>

              <div>
                <div className="pdf-toolbar">
                  <h3 className="sub-section-title">
                    Extracted Reviews ({editedReviews.length})
                  </h3>
                  <button
                    type="button"
                    className="secondary-button"
                    onClick={() =>
                      setEditedReviews((prev) => [
                        ...prev,
                        {
                          row_index: prev.length + 1,
                          section_index: 0,
                          product_name:
                            editedProducts[0]?.product_name ||
                            "Unknown Product (Not available in uploaded file)",
                          original_review: "",
                          source: { filename: uploadData.filename, page: 1 },
                        },
                      ])
                    }
                  >
                    <Plus size={14} />
                    Add Review
                  </button>
                </div>
                <div className="pdf-review-list">
                  {editedReviews.map((rev, idx) => (
                    <div key={idx} className="pdf-review-item">
                      <div className="pdf-review-meta">
                        <span>
                          Review #{idx + 1} &bull; {rev.product_name} &bull; Page{" "}
                          {rev.source?.page || 1}
                        </span>
                        <button
                          type="button"
                          className="icon-delete-btn"
                          onClick={() =>
                            setEditedReviews((prev) =>
                              prev.filter((_, i) => i !== idx)
                            )
                          }
                        >
                          <Trash2 size={14} />
                        </button>
                      </div>
                      <textarea
                        rows={2}
                        value={rev.original_review}
                        onChange={(e) =>
                          setEditedReviews((prev) =>
                            prev.map((r, i) =>
                              i === idx
                                ? { ...r, original_review: e.target.value }
                                : r
                            )
                          )
                        }
                      />
                    </div>
                  ))}
                </div>
              </div>
            </div>
          )}

          {stages.length > 0 && (
            <div className="stages-grid" style={{ marginTop: 18 }}>
              {stages.map((st, idx) => (
                <div
                  key={st.id}
                  className={`stage-card ${getStageBadgeClass(st.status)}`}
                >
                  <div className="stage-top">
                    <span>Stage {idx + 1}</span>
                    {st.status === "Completed" ? (
                      <CheckCircle2 size={14} />
                    ) : st.status === "Processing" ? (
                      <LoaderCircle size={14} className="spin" />
                    ) : st.status === "Partially completed" ? (
                      <AlertTriangle size={14} />
                    ) : st.status === "Failed" ? (
                      <AlertCircle size={14} />
                    ) : (
                      <Clock size={14} />
                    )}
                  </div>
                  <strong>{st.label}</strong>
                  <span className="stage-status-label">{st.status}</span>
                </div>
              ))}
            </div>
          )}

          <div className="analysis-actions-bar">
            <span className="analysis-hint">
              Runs deterministic Product, Price, Rating &amp; Review extraction
              strictly on your uploaded file before sentiment prediction.
            </span>
            <button
              type="button"
              className="primary-button"
              onClick={handleRunAgentExtraction}
              disabled={extractingPreview || analyzing || uploading}
            >
              {extractingPreview ? (
                <>
                  <LoaderCircle size={16} className="spin" />
                  Running Product Intelligence Agent...
                </>
              ) : (
                <>
                  <Bot size={16} />
                  Run Product Intelligence Agent
                </>
              )}
            </button>
          </div>
        </section>
      )}

      {/* Step 4 & Step 5: Structured Extracted Product Dataset + Analyse Extracted Reviews */}
      {structuredPreview && (
        <section className="panel bulk-section">
          <div className="panel-heading">
            <div>
              <h2>Step 4 &amp; 5: Verify Extracted Product Dataset &amp; Analyse Reviews</h2>
              <p>
                {structuredPreview.counts.total_records} records &bull;{" "}
                {structuredPreview.counts.products_identified} product(s) &bull;{" "}
                {structuredPreview.counts.valid_reviews} valid review(s) &bull;{" "}
                {structuredPreview.counts.skipped_reviews} skipped/empty
              </p>
            </div>
            <button
              type="button"
              className="primary-button"
              onClick={handleAnalyseExtractedReviews}
              disabled={analyzing || extractingPreview}
            >
              {analyzing ? (
                <>
                  <LoaderCircle size={16} className="spin" />
                  Analysing Extracted Reviews...
                </>
              ) : (
                <>
                  <Play size={16} />
                  Analyse Extracted Reviews
                </>
              )}
            </button>
          </div>

          <div className="bulk-table-wrap">
            <table className="bulk-table">
              <thead>
                <tr>
                  <th>ProductName</th>
                  <th>ProductPrice</th>
                  <th>ProductRating</th>
                  <th>ProductReview</th>
                  <th>SourceReference</th>
                  <th>ExtractionStatus</th>
                </tr>
              </thead>
              <tbody>
                {paginatedPreviewRows.map((row) => (
                  <tr key={row.row_index}>
                    <td>{row.ProductName}</td>
                    <td>{row.ProductPrice}</td>
                    <td>{row.ProductRating}</td>
                    <td className="review-text-cell">{row.ProductReview}</td>
                    <td className="source-cell">{row.SourceReference}</td>
                    <td>
                      <span
                        className={`status-pill ${
                          row.is_valid ? "ok" : "skipped"
                        }`}
                      >
                        {row.ExtractionStatus}
                      </span>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {totalPreviewPages > 1 && (
            <div className="pagination-bar">
              <span>
                Page {safePreviewPage} of {totalPreviewPages}
              </span>
              <div className="pagination-buttons">
                <button
                  type="button"
                  className="secondary-button"
                  disabled={safePreviewPage <= 1}
                  onClick={() => setPreviewPage((p) => Math.max(1, p - 1))}
                >
                  <ChevronLeft size={15} />
                  Previous
                </button>
                <button
                  type="button"
                  className="secondary-button"
                  disabled={safePreviewPage >= totalPreviewPages}
                  onClick={() =>
                    setPreviewPage((p) => Math.min(totalPreviewPages, p + 1))
                  }
                >
                  Next
                  <ChevronRight size={15} />
                </button>
              </div>
            </div>
          )}
        </section>
      )}

      {/* Step 6 & Step 7: Final Results, Product Filtering, Charts, and Downloads */}
      {analysisResult && dashboard && (
        <>
          <div className="bulk-results-header">
            <div>
              <h2>Step 6 &amp; 7: Analysis Results &amp; Reports</h2>
              <p>
                File: <strong>{analysisResult.filename}</strong>
              </p>
            </div>
            <div className="download-group">
              <button
                type="button"
                className="secondary-button"
                onClick={() => handleDownload("products_csv")}
                disabled={!!downloadingFormat}
              >
                <Download size={15} />
                Products CSV
              </button>
              <button
                type="button"
                className="secondary-button"
                onClick={() => handleDownload("predictions_csv")}
                disabled={!!downloadingFormat}
              >
                <Download size={15} />
                Review Predictions CSV
              </button>
              <button
                type="button"
                className="secondary-button"
                onClick={() => handleDownload("xlsx")}
                disabled={!!downloadingFormat}
              >
                <Download size={15} />
                Excel Report
              </button>
              <button
                type="button"
                className="primary-button"
                onClick={() => handleDownload("pdf")}
                disabled={!!downloadingFormat}
              >
                <Download size={15} />
                PDF Intelligence Report
              </button>
            </div>
          </div>

          <div className="stats-grid bulk-kpi-5">
            <div className="stat-card">
              <div className="stat-icon blue">
                <Package />
              </div>
              <div className="stat-label">Total Reviews</div>
              <div className="stat-value">{dashboard.total_extracted_reviews}</div>
              <div className="stat-note">
                {dashboard.identified_products} product(s) &bull;{" "}
                {dashboard.products_with_prices} priced
              </div>
            </div>

            <div className="stat-card">
              <div className="stat-icon purple">
                <MessageSquare />
              </div>
              <div className="stat-label">Successfully Predicted</div>
              <div className="stat-value">{dashboard.valid_reviews}</div>
              <div className="stat-note">
                {dashboard.products_with_ratings} product(s) with ratings
              </div>
            </div>

            <div className="stat-card">
              <div className="stat-icon green">
                <TrendingUp />
              </div>
              <div className="stat-label">Positive Reviews</div>
              <div className="stat-value">{dashboard.total_positive}</div>
              <div className="stat-note">
                {dashboard.valid_reviews > 0
                  ? `${((dashboard.total_positive / dashboard.valid_reviews) * 100).toFixed(1)}% of predicted`
                  : "0%"}
              </div>
            </div>

            <div className="stat-card">
              <div className="stat-icon red">
                <TrendingDown />
              </div>
              <div className="stat-label">Negative Reviews</div>
              <div className="stat-value">{dashboard.total_negative}</div>
              <div className="stat-note">
                {dashboard.valid_reviews > 0
                  ? `${((dashboard.total_negative / dashboard.valid_reviews) * 100).toFixed(1)}% of predicted`
                  : "0%"}
              </div>
            </div>

            <div className="stat-card">
              <div className="stat-icon blue">
                <AlertTriangle />
              </div>
              <div className="stat-label">Skipped Reviews</div>
              <div className="stat-value">{skippedTotal}</div>
              <div className="stat-note">Empty, URL-only, or invalid</div>
            </div>
          </div>

          <div className="info-banner bulk-disclaimer">
            <div className="info-icon">
              <ShieldAlert size={19} />
            </div>
            <div>
              <strong>Uploaded File Data vs. Model Predictions</strong>
              <p>
                Product names, prices, and customer ratings come strictly from
                your uploaded file. Positive/Negative counts and confidence
                scores are generated by the existing TF-IDF + Logistic
                Regression model and are not model test-set accuracy.
              </p>
            </div>
          </div>

          <div className="bulk-charts-grid">
            <section className="panel">
              <div className="panel-heading">
                <div>
                  <h2>Overall Sentiment Share</h2>
                  <p>Across all valid analysed reviews</p>
                </div>
              </div>
              {pieData.length > 0 ? (
                <ResponsiveContainer width="100%" height={250}>
                  <PieChart>
                    <Pie
                      data={pieData}
                      dataKey="value"
                      nameKey="name"
                      innerRadius={60}
                      outerRadius={90}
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
                <div className="bulk-empty-chart">No valid reviews to chart.</div>
              )}
            </section>

            <section className="panel">
              <div className="panel-heading">
                <div>
                  <h2>Product-wise Sentiment Distribution</h2>
                  <p>Positive vs. negative counts per identified product</p>
                </div>
              </div>
              <ResponsiveContainer width="100%" height={250}>
                <BarChart data={productBarData}>
                  <CartesianGrid strokeDasharray="3 3" stroke="#eef0f6" />
                  <XAxis dataKey="name" tick={{ fontSize: 11 }} />
                  <YAxis allowDecimals={false} tick={{ fontSize: 11 }} />
                  <Tooltip />
                  <Legend />
                  <Bar dataKey="Positive" fill="#16a37a" radius={[4, 4, 0, 0]} />
                  <Bar dataKey="Negative" fill="#ef6262" radius={[4, 4, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </section>
          </div>

          {/* Product-level Filter & Detail View */}
          <section className="panel bulk-section">
            <div className="panel-heading product-select-header">
              <div>
                <h2>Product-Level Details &amp; Review Predictions</h2>
                <p>Filter by product, sentiment, status, or keyword</p>
              </div>
              <select
                className="product-selector"
                value={selectedProductName}
                onChange={(e) => {
                  setSelectedProductName(e.target.value);
                  setCurrentPage(1);
                }}
              >
                <option value="ALL">
                  All Products ({analysisResult.products.length})
                </option>
                {analysisResult.products.map((p) => (
                  <option key={p.product_name} value={p.product_name}>
                    {p.product_name} ({p.valid_reviews} analysed)
                  </option>
                ))}
              </select>
            </div>

            {selectedProduct && (
              <>
                <div className="product-detail-cards">
                  <div className="detail-box">
                    <h4>
                      <Package size={15} /> Product Info
                    </h4>
                    <div className="detail-row">
                      <span>Name</span>
                      <strong>{selectedProduct.product_name}</strong>
                    </div>
                    <div className="detail-row">
                      <span>ID / ASIN</span>
                      <strong>{selectedProduct.product_id}</strong>
                    </div>
                    <div className="detail-row">
                      <span>Description</span>
                      <strong>{selectedProduct.description}</strong>
                    </div>
                  </div>
                  <div className="detail-box">
                    <h4>
                      <Tag size={15} /> Price &amp; Rating (File)
                    </h4>
                    <div className="detail-row">
                      <span>Price</span>
                      <strong>
                        {selectedProduct.price} ({selectedProduct.currency})
                      </strong>
                    </div>
                    <div className="detail-row">
                      <span>
                        <Star size={12} /> Customer Rating
                      </span>
                      <strong>{selectedProduct.customer_rating}</strong>
                    </div>
                    <div className="detail-row">
                      <span>Avg. ML Confidence</span>
                      <strong>{selectedProduct.average_confidence}%</strong>
                    </div>
                  </div>
                  <div className="detail-box">
                    <h4>
                      <Bot size={15} /> Sentiment Breakdown
                    </h4>
                    <div className="detail-row">
                      <span>Analysed / Total</span>
                      <strong>
                        {selectedProduct.valid_reviews} /{" "}
                        {selectedProduct.total_reviews}
                      </strong>
                    </div>
                    <div className="detail-row">
                      <span>Positive</span>
                      <strong>
                        {selectedProduct.positive_reviews} (
                        {selectedProduct.positive_percentage}%)
                      </strong>
                    </div>
                    <div className="detail-row">
                      <span>Negative</span>
                      <strong>
                        {selectedProduct.negative_reviews} (
                        {selectedProduct.negative_percentage}%)
                      </strong>
                    </div>
                  </div>
                </div>

                {selectedProduct.feedback_themes?.length > 0 && (
                  <div className="themes-section">
                    <h3 className="sub-section-title">
                      Feedback Themes (Supported by Actual Reviews)
                    </h3>
                    <div className="themes-grid">
                      {selectedProduct.feedback_themes.map((t) => (
                        <div key={t.theme} className="theme-card">
                          <div className="theme-header">
                            <strong>{t.theme}</strong>
                            <span className="subtle-tag">
                              {t.mention_count} mention(s)
                            </span>
                          </div>
                          <div className="theme-counts">
                            <span className="pos-text">
                              +{t.positive_mentions} positive
                            </span>
                            <span className="neg-text">
                              -{t.negative_mentions} negative
                            </span>
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}
              </>
            )}

            <div className="table-controls">
              <div className="search-box">
                <Search size={15} />
                <input
                  type="text"
                  placeholder="Search product, original review, or cleaned review..."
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
                <option value="analyzed">Analysed</option>
                <option value="skipped">Skipped / Invalid</option>
              </select>
            </div>

            <div className="bulk-table-wrap">
              <table className="bulk-table results-table">
                <thead>
                  <tr>
                    <th>#</th>
                    <th>ProductName</th>
                    <th>ProductPrice</th>
                    <th>ProductRating</th>
                    <th>ProductReview</th>
                    <th>PredictedSentiment</th>
                    <th>Confidence</th>
                    <th>Status</th>
                  </tr>
                </thead>
                <tbody>
                  {paginatedResults.length > 0 ? (
                    paginatedResults.map((row) => (
                      <tr key={row.row_index}>
                        <td>{row.row_index}</td>
                        <td>{row.product_name}</td>
                        <td>
                          {row.price && row.price !== "Not available in uploaded file" && row.currency && row.currency !== "Not available in uploaded file"
                            ? `${row.price} (${row.currency})`
                            : row.price || "Not available in uploaded file"}
                        </td>
                        <td>{row.rating_raw || "Not available in uploaded file"}</td>
                        <td className="review-text-cell">
                          {row.original_review || "—"}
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
                        </td>
                      </tr>
                    ))
                  ) : (
                    <tr>
                      <td colSpan={8} className="empty-table-row">
                        No records match your current filters.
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
