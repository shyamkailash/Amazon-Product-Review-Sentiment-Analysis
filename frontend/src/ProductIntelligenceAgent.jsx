import { useMemo, useRef, useState } from "react";
import {
  Bot,
  UploadCloud,
  FileText,
  Trash2,
  Play,
  LoaderCircle,
  AlertCircle,
  CheckCircle2,
  Clock,
  AlertTriangle,
  Download,
  Package,
  Tag,
  Star,
  MessageSquare,
  TrendingUp,
  TrendingDown,
  ShieldAlert,
  Plus,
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
import "./ProductIntelligenceAgent.css";

const ALLOWED_EXTENSIONS = [".csv", ".pdf"];
const MAX_FILE_SIZE_BYTES = 15 * 1024 * 1024;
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

export default function ProductIntelligenceAgent({ api }) {
  const fileInputRef = useRef(null);

  const [dragActive, setDragActive] = useState(false);
  const [selectedFile, setSelectedFile] = useState(null);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [uploadData, setUploadData] = useState(null);

  // CSV column mapping state
  const [colMapping, setColMapping] = useState({
    review_column: "",
    product_column: "",
    product_id_column: "",
    description_column: "",
    price_column: "",
    rating_column: "",
  });

  // PDF editable preview state
  const [editedProducts, setEditedProducts] = useState([]);
  const [editedReviews, setEditedReviews] = useState([]);

  // Pipeline & results state
  const [stages, setStages] = useState([
    { id: "validation", label: "File validation", status: "Pending" },
    { id: "product_identification", label: "Product identification", status: "Pending" },
    { id: "review_extraction", label: "Review extraction", status: "Pending" },
    { id: "price_extraction", label: "Price extraction", status: "Pending" },
    { id: "rating_extraction", label: "Rating extraction", status: "Pending" },
    { id: "sentiment_prediction", label: "Sentiment prediction", status: "Pending" },
    { id: "report_generation", label: "Report generation", status: "Pending" },
  ]);
  const [analyzing, setAnalyzing] = useState(false);
  const [analysisResult, setAnalysisResult] = useState(null);
  const [selectedProductName, setSelectedProductName] = useState("");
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
    setStages([
      { id: "validation", label: "File validation", status: "Pending" },
      { id: "product_identification", label: "Product identification", status: "Pending" },
      { id: "review_extraction", label: "Review extraction", status: "Pending" },
      { id: "price_extraction", label: "Price extraction", status: "Pending" },
      { id: "rating_extraction", label: "Rating extraction", status: "Pending" },
      { id: "sentiment_prediction", label: "Sentiment prediction", status: "Pending" },
      { id: "report_generation", label: "Report generation", status: "Pending" },
    ]);
    setAnalyzing(false);
    setAnalysisResult(null);
    setSelectedProductName("");
    setError("");
    if (fileInputRef.current) fileInputRef.current.value = "";
  }

  async function handleFileSelected(file) {
    if (!file) return;
    setError("");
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
      setStages((prev) =>
        prev.map((s) => (s.id === "validation" ? { ...s, status: "Failed" } : s))
      );
      setError(
        err.response?.data?.detail ||
          "Failed to upload or extract file. Check that FastAPI is running."
      );
    } finally {
      setUploading(false);
    }
  }

  async function handleRunAgent() {
    if (!uploadData || analyzing) return;
    if (uploadData.file_type === "csv" && !colMapping.review_column) {
      setError("Please select the Review Text column before running the agent.");
      return;
    }

    setAnalyzing(true);
    setError("");
    setStages((prev) =>
      prev.map((s) =>
        s.id === "sentiment_prediction" || s.id === "report_generation"
          ? { ...s, status: "Processing" }
          : s
      )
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

      const response = await api.post("/agent/analyze", payload, {
        timeout: 120000,
      });

      const resData = response.data;
      setAnalysisResult(resData);
      setStages(resData.stages || []);
      if (resData.products?.length > 0) {
        setSelectedProductName(resData.products[0].product_name);
      }
    } catch (err) {
      setStages((prev) =>
        prev.map((s) =>
          s.status === "Processing" ? { ...s, status: "Failed" } : s
        )
      );
      setError(
        err.response?.data?.detail ||
          "Product Intelligence Agent analysis failed. Please try again."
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

  const selectedProduct = useMemo(() => {
    if (!analysisResult?.products?.length) return null;
    return (
      analysisResult.products.find(
        (p) => p.product_name === selectedProductName
      ) || analysisResult.products[0]
    );
  }, [analysisResult, selectedProductName]);

  const selectedProductReviews = useMemo(() => {
    if (!analysisResult?.reviews || !selectedProduct) return [];
    return analysisResult.reviews.filter(
      (r) => r.product_name === selectedProduct.product_name
    );
  }, [analysisResult, selectedProduct]);

  const dashboard = analysisResult?.dashboard;
  const overallPieData = dashboard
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
    <div className="agent-page">
      <div className="welcome-section page-heading">
        <div>
          <span className="eyebrow">FILE-BASED INTELLIGENCE</span>
          <h1>Product Intelligence Agent</h1>
          <p>
            Automatically extract product names, prices, currency, star ratings,
            customer reviews, and feedback themes strictly from your uploaded CSV
            or PDF files using the trained sentiment pipeline.
          </p>
        </div>
      </div>

      {error && (
        <div className="agent-alert error" role="alert">
          <AlertCircle size={18} />
          <span>{error}</span>
        </div>
      )}

      {/* A. Upload Section */}
      <section className="panel">
        <div className="panel-heading">
          <div>
            <h2>1. Upload Product & Review File</h2>
            <p>
              Accepts CSV (.csv) and PDF (.pdf — text-based or scanned with OCR).
              Operates strictly on uploaded file data without external lookups.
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
          className={`agent-dropzone ${dragActive ? "drag-active" : ""}`}
          onDragOver={(e) => {
            e.preventDefault();
            setDragActive(true);
          }}
          onDragLeave={() => setDragActive(false)}
          onDrop={(e) => {
            e.preventDefault();
            setDragActive(false);
            const f = e.dataTransfer.files?.[0];
            if (f) handleFileSelected(f);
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
              <LoaderCircle size={25} className="spin" />
            ) : (
              <UploadCloud size={25} />
            )}
          </div>
          <div className="dropzone-text">
            <strong>
              {uploading
                ? `Extracting file data (${uploadProgress}%)...`
                : "Drag & drop a CSV or PDF file here"}
            </strong>
            <span>or browse from your computer (max 15 MB)</span>
          </div>
          <button
            type="button"
            className="primary-button"
            onClick={() => fileInputRef.current?.click()}
            disabled={uploading || analyzing}
          >
            <Bot size={16} />
            Browse CSV / PDF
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
                  {uploadData.total_records} record(s)
                </span>
              </div>
            </div>
            <span className="subtle-tag">Source verified</span>
          </div>
        )}
      </section>

      {/* B. Agent Processing Stages */}
      <section className="panel">
        <div className="panel-heading">
          <div>
            <h2>2. Agent Processing Pipeline</h2>
            <p>Live status of each deterministic extraction and ML stage</p>
          </div>
        </div>
        <div className="stages-grid">
          {stages.map((st, idx) => (
            <div
              key={st.id}
              className={`stage-card ${getStageBadgeClass(st.status)}`}
            >
              <div className="stage-top">
                <span className="stage-num">Stage {idx + 1}</span>
                {st.status === "Completed" ? (
                  <CheckCircle2 size={15} />
                ) : st.status === "Processing" ? (
                  <LoaderCircle size={15} className="spin" />
                ) : st.status === "Partially completed" ? (
                  <AlertTriangle size={15} />
                ) : st.status === "Failed" ? (
                  <AlertCircle size={15} />
                ) : (
                  <Clock size={15} />
                )}
              </div>
              <strong>{st.label}</strong>
              <span className="stage-status-label">{st.status}</span>
            </div>
          ))}
        </div>
      </section>

      {/* C. Extracted Data Preview & Verification */}
      {uploadData && (
        <section className="panel">
          <div className="panel-heading">
            <div>
              <h2>3. Extracted Data Preview & Verification</h2>
              <p>
                Inspect or correct detected columns, product names, prices, and
                review segments before running final sentiment intelligence.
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
                      onChange={(e) =>
                        setColMapping((prev) => ({
                          ...prev,
                          [field.key]: e.target.value,
                        }))
                      }
                      disabled={analyzing}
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
                          <th key={col}>{col}</th>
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
                  Identified Products ({editedProducts.length})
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

          <div className="analysis-actions-bar">
            <span className="analysis-hint">
              Missing fields remain marked as &ldquo;Not available in uploaded
              file&rdquo; and are never fabricated.
            </span>
            <button
              type="button"
              className="primary-button"
              onClick={handleRunAgent}
              disabled={analyzing || uploading}
            >
              {analyzing ? (
                <>
                  <LoaderCircle size={16} className="spin" />
                  Running Product Intelligence...
                </>
              ) : (
                <>
                  <Play size={16} />
                  Run Product Intelligence Agent
                </>
              )}
            </button>
          </div>
        </section>
      )}

      {/* D, E, F: Dashboard, Product-Level Results, Downloads */}
      {analysisResult && dashboard && (
        <>
          <div className="bulk-results-header">
            <div>
              <h2>Product Intelligence Dashboard</h2>
              <p>
                Source: <strong>{analysisResult.filename}</strong>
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
                Predictions CSV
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
                PDF Report
              </button>
            </div>
          </div>

          <div className="agent-kpi-grid">
            <div className="stat-card">
              <div className="stat-icon blue">
                <Package />
              </div>
              <div className="stat-label">Identified Products</div>
              <div className="stat-value">{dashboard.identified_products}</div>
              <div className="stat-note">
                {dashboard.products_with_prices} with price &bull;{" "}
                {dashboard.products_with_ratings} with rating
              </div>
            </div>
            <div className="stat-card">
              <div className="stat-icon purple">
                <MessageSquare />
              </div>
              <div className="stat-label">Extracted Reviews</div>
              <div className="stat-value">{dashboard.total_extracted_reviews}</div>
              <div className="stat-note">{dashboard.valid_reviews} valid analyzed</div>
            </div>
            <div className="stat-card">
              <div className="stat-icon green">
                <TrendingUp />
              </div>
              <div className="stat-label">Positive Reviews</div>
              <div className="stat-value">{dashboard.total_positive}</div>
              <div className="stat-note">ML sentiment prediction</div>
            </div>
            <div className="stat-card">
              <div className="stat-icon red">
                <TrendingDown />
              </div>
              <div className="stat-label">Negative Reviews</div>
              <div className="stat-value">{dashboard.total_negative}</div>
              <div className="stat-note">ML sentiment prediction</div>
            </div>
          </div>

          <div className="info-banner bulk-disclaimer">
            <div className="info-icon">
              <ShieldAlert size={19} />
            </div>
            <div>
              <strong>Traceability & Rating Separation</strong>
              <p>
                Customer star ratings shown below are extracted strictly from
                the uploaded file. Model-predicted sentiments and confidence
                scores are never converted into star ratings.
              </p>
            </div>
          </div>

          <div className="bulk-charts-grid">
            <section className="panel">
              <div className="panel-heading">
                <div>
                  <h2>Overall Sentiment Share</h2>
                  <p>Across all valid extracted product reviews</p>
                </div>
              </div>
              {overallPieData.length > 0 ? (
                <ResponsiveContainer width="100%" height={250}>
                  <PieChart>
                    <Pie
                      data={overallPieData}
                      dataKey="value"
                      nameKey="name"
                      innerRadius={60}
                      outerRadius={90}
                      paddingAngle={4}
                    >
                      {overallPieData.map((entry) => (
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
                  <h2>Sentiment by Product</h2>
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

          {/* E. Product-Level Inspector */}
          {selectedProduct && (
            <section className="panel">
              <div className="panel-heading product-select-header">
                <div>
                  <h2>Product-Level Intelligence</h2>
                  <p>Select a product to inspect its extracted details, themes, and reviews</p>
                </div>
                <select
                  className="product-selector"
                  value={selectedProduct.product_name}
                  onChange={(e) => setSelectedProductName(e.target.value)}
                >
                  {analysisResult.products.map((p) => (
                    <option key={p.product_name} value={p.product_name}>
                      {p.product_name} ({p.valid_reviews} reviews)
                    </option>
                  ))}
                </select>
              </div>

              <div className="product-detail-cards">
                <div className="detail-box">
                  <h4>
                    <Package size={15} /> Product Information
                  </h4>
                  <div className="detail-row">
                    <span>Name</span>
                    <strong>{selectedProduct.product_name}</strong>
                  </div>
                  <div className="detail-row">
                    <span>Identifier / ASIN</span>
                    <strong>{selectedProduct.product_id}</strong>
                  </div>
                  <div className="detail-row">
                    <span>Description</span>
                    <strong>{selectedProduct.description}</strong>
                  </div>
                </div>

                <div className="detail-box">
                  <h4>
                    <Tag size={15} /> Price & Rating (From File)
                  </h4>
                  <div className="detail-row">
                    <span>Price / Currency</span>
                    <strong>
                      {selectedProduct.price} ({selectedProduct.currency})
                    </strong>
                  </div>
                  <div className="detail-row">
                    <span>Price Status</span>
                    <strong>{selectedProduct.price_extraction_status}</strong>
                  </div>
                  <div className="detail-row">
                    <span>
                      <Star size={12} /> Customer Rating
                    </span>
                    <strong>{selectedProduct.customer_rating}</strong>
                  </div>
                </div>

                <div className="detail-box">
                  <h4>
                    <Bot size={15} /> ML Sentiment Summary
                  </h4>
                  <div className="detail-row">
                    <span>Valid / Total</span>
                    <strong>
                      {selectedProduct.valid_reviews} /{" "}
                      {selectedProduct.total_reviews}
                    </strong>
                  </div>
                  <div className="detail-row">
                    <span>Positive / Negative</span>
                    <strong>
                      {selectedProduct.positive_reviews} ({selectedProduct.positive_percentage}%) /{" "}
                      {selectedProduct.negative_reviews} ({selectedProduct.negative_percentage}%)
                    </strong>
                  </div>
                  <div className="detail-row">
                    <span>Avg. Confidence</span>
                    <strong>{selectedProduct.average_confidence}%</strong>
                  </div>
                </div>
              </div>

              {selectedProduct.feedback_themes?.length > 0 && (
                <div className="themes-section">
                  <h3 className="sub-section-title">
                    Extracted Customer Feedback Themes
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

              <div className="bulk-table-wrap">
                <table className="bulk-table">
                  <thead>
                    <tr>
                      <th>#</th>
                      <th>Customer Review</th>
                      <th>Sentiment</th>
                      <th>Confidence</th>
                      <th>Rating (File)</th>
                      <th>Source</th>
                    </tr>
                  </thead>
                  <tbody>
                    {selectedProductReviews.map((r) => (
                      <tr key={r.row_index}>
                        <td>{r.row_index}</td>
                        <td className="review-text-cell">
                          {r.original_review || "—"}
                        </td>
                        <td>
                          {r.predicted_sentiment ? (
                            <span
                              className={`sentiment-pill ${r.predicted_sentiment.toLowerCase()}`}
                            >
                              {r.predicted_sentiment}
                            </span>
                          ) : (
                            r.status
                          )}
                        </td>
                        <td>
                          {r.confidence !== null && r.confidence !== undefined
                            ? `${r.confidence}%`
                            : "—"}
                        </td>
                        <td>{r.rating_raw}</td>
                        <td className="source-cell">
                          {r.source?.row
                            ? `Row ${r.source.row}`
                            : `Page ${r.source?.page || 1}`}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            </section>
          )}
        </>
      )}
    </div>
  );
}
