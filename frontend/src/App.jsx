import { useEffect, useRef, useState } from "react";
import axios from "axios";
import {
  LayoutDashboard,
  ScanSearch,
  ChartNoAxesCombined,
  BrainCircuit,
  MessageSquare,
  TrendingUp,
  TrendingDown,
  Activity,
  Server,
  Send,
  Clock3,
  AlertCircle,
  LoaderCircle,
  Star,
  Menu,
  X,
  FileSpreadsheet,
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
import "./App.css";
import BulkReviewAnalysis from "./BulkReviewAnalysis";

const API = axios.create({
  baseURL: "http://127.0.0.1:8000",
  timeout: 10000,
});

const navigation = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "analyzer", label: "Sentiment Analyzer", icon: ScanSearch },
  { id: "bulk", label: "Bulk Review Analysis", icon: FileSpreadsheet },
  { id: "analytics", label: "Review Analytics", icon: ChartNoAxesCombined },
  { id: "performance", label: "Model Performance", icon: BrainCircuit },
];

function App() {
  const [activePage, setActivePage] = useState("overview");
  const [mobileMenu, setMobileMenu] = useState(false);
  const [review, setReview] = useState("");
  const [history, setHistory] = useState([]);
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [apiStatus, setApiStatus] = useState("checking");
  const [metrics, setMetrics] = useState(null);
  const [error, setError] = useState("");
  const processedBulkIdsRef = useRef(new Set());

  function handleBulkAnalysisComplete(analysisResult) {
    if (!analysisResult?.analysis_id || !analysisResult?.reviews) return;
    if (processedBulkIdsRef.current.has(analysisResult.analysis_id)) return;
    processedBulkIdsRef.current.add(analysisResult.analysis_id);

    const timestamp = new Date().toLocaleTimeString();
    const analyzedItems = analysisResult.reviews
      .filter((r) => r.status === "Analyzed" && r.predicted_sentiment)
      .map((r) => ({
        original_review: r.original_review,
        cleaned_review: r.cleaned_review,
        sentiment: r.predicted_sentiment,
        sentiment_label: r.sentiment_label,
        confidence: r.confidence,
        id: `${analysisResult.analysis_id}-${r.row_index}`,
        createdAt: timestamp,
      }));

    if (analyzedItems.length > 0) {
      setHistory((previous) => [...analyzedItems, ...previous]);
    }
  }

  useEffect(() => {
    checkBackend();
    loadModelPerformance();
  }, []);

  async function checkBackend() {
    try {
      await API.get("/health");
      setApiStatus("online");
    } catch {
      setApiStatus("offline");
    }
  }

  async function loadModelPerformance() {
    try {
      const response = await API.get("/model-performance");
      setMetrics(response.data);
    } catch {
      setMetrics(null);
    }
  }

  async function analyzeReview(event) {
    event.preventDefault();

    if (!review.trim()) {
      setError("Please enter a product review.");
      return;
    }

    setLoading(true);
    setError("");
    setResult(null);

    try {
      const response = await API.post("/predict", {
        review: review.trim(),
      });

      const prediction = {
        ...response.data,
        id: Date.now(),
        createdAt: new Date().toLocaleTimeString(),
      };

      setResult(prediction);
      setHistory((previous) => [prediction, ...previous]);
    } catch (err) {
      setError(
        err.response?.data?.detail ||
          "Unable to connect to the prediction API. Check whether FastAPI is running."
      );
    } finally {
      setLoading(false);
    }
  }

  const positiveCount = history.filter(
    (item) => item.sentiment === "Positive"
  ).length;

  const negativeCount = history.filter(
    (item) => item.sentiment === "Negative"
  ).length;

  const totalAnalyzed = history.length;

  const sentimentData = [
    { name: "Positive", value: positiveCount },
    { name: "Negative", value: negativeCount },
  ].filter((item) => item.value > 0);

  const chartColors = ["#16a37a", "#ef6262"];

  const performanceCards = [
    { label: "Accuracy", key: "accuracy" },
    { label: "Precision", key: "precision" },
    { label: "Recall", key: "recall" },
    { label: "F1 Score", key: "f1" },
  ];

  function renderOverview() {
    return (
      <>
        <div className="welcome-section">
          <div>
            <span className="eyebrow">WORKSPACE OVERVIEW</span>
            <h1>Review Intelligence</h1>
            <p>
              Understand customer opinions through machine learning-powered
              sentiment analysis.
            </p>
          </div>
          <button
            className="primary-button"
            onClick={() => setActivePage("analyzer")}
          >
            <ScanSearch size={18} />
            Analyze a Review
          </button>
        </div>

        <div className="stats-grid">
          <StatCard
            icon={<MessageSquare />}
            label="Reviews Analyzed"
            value={totalAnalyzed}
            note="This session"
            color="blue"
          />
          <StatCard
            icon={<TrendingUp />}
            label="Positive Reviews"
            value={positiveCount}
            note="This session"
            color="green"
          />
          <StatCard
            icon={<TrendingDown />}
            label="Negative Reviews"
            value={negativeCount}
            note="This session"
            color="red"
          />
          <StatCard
            icon={<Activity />}
            label="Model Accuracy"
            value={
              metrics?.accuracy != null
                ? `${Number(metrics.accuracy).toFixed(2)}%`
                : "—"
            }
            note="Evaluation test set"
            color="purple"
          />
        </div>

        <div className="content-grid">
          <section className="panel chart-panel">
            <div className="panel-heading">
              <div>
                <h2>Sentiment Distribution</h2>
                <p>Based on reviews analyzed in this session</p>
              </div>
              <span className="subtle-tag">Live session</span>
            </div>

            {sentimentData.length > 0 ? (
              <div className="pie-container">
                <ResponsiveContainer width="100%" height={260}>
                  <PieChart>
                    <Pie
                      data={sentimentData}
                      dataKey="value"
                      nameKey="name"
                      innerRadius={65}
                      outerRadius={95}
                      paddingAngle={5}
                    >
                      {sentimentData.map((entry, index) => (
                        <Cell
                          key={entry.name}
                          fill={chartColors[index]}
                        />
                      ))}
                    </Pie>
                    <Tooltip />
                    <Legend />
                  </PieChart>
                </ResponsiveContainer>
              </div>
            ) : (
              <EmptyState
                icon={<ChartNoAxesCombined size={30} />}
                title="No review data yet"
                description="Analyze a product review to see its sentiment distribution here."
              />
            )}
          </section>

          <section className="panel activity-panel">
            <div className="panel-heading">
              <div>
                <h2>Recent Predictions</h2>
                <p>Your latest analysis activity</p>
              </div>
              <Clock3 size={19} className="muted-icon" />
            </div>

            {history.length > 0 ? (
              <div className="activity-list">
                {history.slice(0, 5).map((item) => (
                  <div className="activity-item" key={item.id}>
                    <span
                      className={`activity-indicator ${
                        item.sentiment === "Positive" ? "positive" : "negative"
                      }`}
                    />
                    <div className="activity-details">
                      <strong>{item.sentiment} sentiment</strong>
                      <p>{item.original_review}</p>
                    </div>
                    <span className="activity-time">{item.createdAt}</span>
                  </div>
                ))}
              </div>
            ) : (
              <EmptyState
                icon={<MessageSquare size={28} />}
                title="No activity recorded"
                description="Your analyzed reviews will appear here."
              />
            )}
          </section>
        </div>

        <div className="info-banner">
          <div className="info-icon">
            <BrainCircuit size={22} />
          </div>
          <div>
            <strong>Powered by Logistic Regression and TF-IDF</strong>
            <p>
              Your application uses the trained sentiment model through a
              FastAPI prediction service.
            </p>
          </div>
        </div>
      </>
    );
  }

  function renderAnalyzer() {
    return (
      <>
        <PageHeading
          eyebrow="SENTIMENT ANALYSIS"
          title="Analyze Product Reviews"
          description="Enter a customer review and let your trained machine learning model classify its sentiment."
        />

        <div className="analyzer-layout">
          <section className="panel analyzer-panel">
            <div className="panel-heading">
              <div>
                <h2>Review Input</h2>
                <p>Enter the product review you want to analyze.</p>
              </div>
              <ScanSearch className="muted-icon" size={22} />
            </div>

            <form onSubmit={analyzeReview}>
              <label htmlFor="review-input">Customer Review</label>
              <textarea
                id="review-input"
                value={review}
                onChange={(event) => setReview(event.target.value)}
                placeholder="Example: This product has excellent quality and fast delivery. I really love it..."
                maxLength={5000}
                rows={8}
              />

              <div className="input-footer">
                <span>{review.length}/5000 characters</span>
                <button
                  type="button"
                  className="text-button"
                  onClick={() => {
                    setReview("");
                    setError("");
                    setResult(null);
                  }}
                >
                  Clear
                </button>
              </div>

              {error && (
                <div className="error-message">
                  <AlertCircle size={17} />
                  {error}
                </div>
              )}

              <button
                type="submit"
                className="primary-button analyze-button"
                disabled={loading || !review.trim()}
              >
                {loading ? (
                  <>
                    <LoaderCircle className="spin" size={18} />
                    Analyzing...
                  </>
                ) : (
                  <>
                    <Send size={17} />
                    Analyze Sentiment
                  </>
                )}
              </button>
            </form>
          </section>

          <section className="panel result-panel">
            <div className="panel-heading">
              <div>
                <h2>Prediction Result</h2>
                <p>Model-generated sentiment classification</p>
              </div>
              <BrainCircuit size={22} className="muted-icon" />
            </div>

            {result ? (
              <div className="result-content">
                <div
                  className={`result-symbol ${
                    result.sentiment === "Positive" ? "positive" : "negative"
                  }`}
                >
                  {result.sentiment === "Positive" ? (
                    <TrendingUp size={34} />
                  ) : (
                    <TrendingDown size={34} />
                  )}
                </div>
                <span className="eyebrow">PREDICTED SENTIMENT</span>
                <h3 className={result.sentiment.toLowerCase()}>
                  {result.sentiment}
                </h3>
                <div className="confidence-block">
                  <div className="confidence-heading">
                    <span>Prediction confidence</span>
                    <strong>
                      {Number(result.confidence).toFixed(2)}%
                    </strong>
                  </div>
                  <div className="confidence-track">
                    <div
                      className={`confidence-fill ${result.sentiment.toLowerCase()}`}
                      style={{
                        width: `${Math.min(
                          100,
                          Math.max(0, Number(result.confidence))
                        )}%`,
                      }}
                    />
                  </div>
                </div>
                <div className="result-review">
                  <span>Analyzed review</span>
                  <p>{result.original_review}</p>
                </div>
                <div className="result-review">
                  <span>Preprocessed text</span>
                  <p>{result.cleaned_review}</p>
                </div>
              </div>
            ) : (
              <EmptyState
                icon={<Star size={30} />}
                title="Awaiting your review"
                description="Submit a product review to see its predicted sentiment and confidence score."
              />
            )}
          </section>
        </div>
      </>
    );
  }

  function renderAnalytics() {
    return (
      <>
        <PageHeading
          eyebrow="REVIEW INSIGHTS"
          title="Review Analytics"
          description="Explore sentiment patterns from the reviews submitted during your current session."
        />

        <div className="stats-grid analytics-stats">
          <StatCard
            icon={<MessageSquare />}
            label="Total Reviews"
            value={totalAnalyzed}
            note="This session"
            color="blue"
          />
          <StatCard
            icon={<TrendingUp />}
            label="Positive"
            value={positiveCount}
            note="This session"
            color="green"
          />
          <StatCard
            icon={<TrendingDown />}
            label="Negative"
            value={negativeCount}
            note="This session"
            color="red"
          />
        </div>

        <section className="panel analytics-panel">
          <div className="panel-heading">
            <div>
              <h2>Sentiment Comparison</h2>
              <p>Number of positive and negative predictions in this session</p>
            </div>
          </div>

          {totalAnalyzed > 0 ? (
            <ResponsiveContainer width="100%" height={330}>
              <BarChart
                data={[
                  { sentiment: "Positive", reviews: positiveCount },
                  { sentiment: "Negative", reviews: negativeCount },
                ]}
                margin={{ top: 20, right: 20, left: 0, bottom: 10 }}
              >
                <CartesianGrid strokeDasharray="3 3" vertical={false} />
                <XAxis dataKey="sentiment" />
                <YAxis allowDecimals={false} />
                <Tooltip />
                <Bar
                  dataKey="reviews"
                  name="Reviews"
                  fill="#5267d9"
                  radius={[7, 7, 0, 0]}
                  barSize={65}
                />
              </BarChart>
            </ResponsiveContainer>
          ) : (
            <EmptyState
              icon={<ChartNoAxesCombined size={30} />}
              title="Analytics will appear here"
              description="Analyze some product reviews to generate session analytics."
            />
          )}
        </section>

        <section className="panel history-panel">
          <div className="panel-heading">
            <div>
              <h2>Prediction History</h2>
              <p>Reviews analyzed in the current browser session</p>
            </div>
            <span className="subtle-tag">{totalAnalyzed} records</span>
          </div>

          {history.length > 0 ? (
            <div className="table-wrapper">
              <table>
                <thead>
                  <tr>
                    <th>Review</th>
                    <th>Sentiment</th>
                    <th>Confidence</th>
                    <th>Time</th>
                  </tr>
                </thead>
                <tbody>
                  {history.map((item) => (
                    <tr key={item.id}>
                      <td className="review-cell">{item.original_review}</td>
                      <td>
                        <span
                          className={`sentiment-badge ${item.sentiment.toLowerCase()}`}
                        >
                          {item.sentiment}
                        </span>
                      </td>
                      <td>{Number(item.confidence).toFixed(2)}%</td>
                      <td>{item.createdAt}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="empty-inline">
              No predictions have been recorded in this session.
            </p>
          )}
        </section>
      </>
    );
  }

  function renderPerformance() {
    return (
      <>
        <PageHeading
          eyebrow="MODEL EVALUATION"
          title="Model Performance"
          description="Evaluation metrics from the trained Logistic Regression sentiment classification model."
        />

        {metrics ? (
          <>
            <div className="stats-grid performance-grid">
              {performanceCards.map((card) => (
                <StatCard
                  key={card.key}
                  icon={<Activity />}
                  label={card.label}
                  value={
                    metrics[card.key] != null
                      ? `${Number(metrics[card.key]).toFixed(2)}%`
                      : "—"
                  }
                  note="Test-set evaluation"
                  color="purple"
                />
              ))}
            </div>

            <section className="panel model-details">
              <div className="panel-heading">
                <div>
                  <h2>Evaluation Details</h2>
                  <p>Information provided by the backend model-performance endpoint.</p>
                </div>
                <BrainCircuit size={22} className="muted-icon" />
              </div>

              <div className="detail-row">
                <span>Model</span>
                <strong>Logistic Regression</strong>
              </div>
              <div className="detail-row">
                <span>Feature extraction</span>
                <strong>TF-IDF Vectorizer</strong>
              </div>
              <div className="detail-row">
                <span>Test samples</span>
                <strong>{metrics.test_samples ?? "—"}</strong>
              </div>
              <div className="detail-row">
                <span>Classification</span>
                <strong>Binary sentiment (Positive / Negative)</strong>
              </div>
              <p className="disclaimer">
                These metrics describe the model's evaluation test set. They
                are not calculated from the reviews submitted in this session.
              </p>
            </section>
          </>
        ) : (
          <section className="panel">
            <EmptyState
              icon={<AlertCircle size={30} />}
              title="Performance metrics unavailable"
              description="Check that the FastAPI backend is running and that the /model-performance endpoint is responding."
            />
          </section>
        )}
      </>
    );
  }

  const pageTitles = {
    overview: "Overview",
    analyzer: "Sentiment Analyzer",
    bulk: "Bulk Review Analysis",
    analytics: "Review Analytics",
    performance: "Model Performance",
  };

  function changePage(page) {
    setActivePage(page);
    setMobileMenu(false);
  }

  return (
    <div className="app-shell">
      {mobileMenu && (
        <button
          className="mobile-overlay"
          aria-label="Close navigation"
          onClick={() => setMobileMenu(false)}
        />
      )}

      <aside className={`sidebar ${mobileMenu ? "sidebar-open" : ""}`}>
        
        <div className="brand">
          <img
            src="/amazon-sentiment-logo.png"
            alt="Amazon Sentiment Analysis Logo"
            className="brand-logo-image"
          />

          <div>
            <strong>ReviewProd<span>AI</span></strong>
            <small>Decode Reviews. Understand Sentiments. Discover Insights.</small>
          </div>

          <button
            className="mobile-close"
            aria-label="Close menu"
            onClick={() => setMobileMenu(false)}
          >
            <X size={20} />
          </button>
        </div>


        <div className="nav-label">WORKSPACE</div>
        <nav className="sidebar-nav">
          {navigation.map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.id}
                className={`nav-item ${
                  activePage === item.id ? "active" : ""
                }`}
                onClick={() => changePage(item.id)}
              >
                <Icon size={19} />
                <span>{item.label}</span>
              </button>
            );
          })}
        </nav>

        <div className="sidebar-bottom">
          <div className="backend-card">
            <div className="backend-heading">
              <Server size={17} />
              <strong>Backend API</strong>
            </div>
            <div className="backend-status">
              <span className={`status-dot ${apiStatus}`} />
              {apiStatus === "online"
                ? "Connected"
                : apiStatus === "offline"
                  ? "Disconnected"
                  : "Checking..."}
            </div>
            <button className="retry-button" onClick={checkBackend}>
              Check connection
            </button>
          </div>
          <div className="sidebar-footer">
            <span>AMAZON REVIEW ANALYSIS</span>
            <span>Version 1.0.0</span>
          </div>
        </div>
      </aside>

      <main className="main-area">
        <header className="topbar">
          <div className="topbar-left">
            <button
              className="mobile-menu-button"
              aria-label="Open navigation"
              onClick={() => setMobileMenu(true)}
            >
              <Menu size={21} />
            </button>
            <span>Workspace</span>
            <span className="breadcrumb-divider">/</span>
            <strong>{pageTitles[activePage]}</strong>
          </div>
          <div className="topbar-right">
            <span className="topbar-status">
              <span className={`status-dot ${apiStatus}`} />
              {apiStatus === "online" ? "API Online" : "API Status"}
            </span>
            <div className="user-avatar">AI</div>
          </div>
        </header>

        <div className="page-content">
          {activePage === "overview" && renderOverview()}
          {activePage === "analyzer" && renderAnalyzer()}
          {activePage === "bulk" && (
            <BulkReviewAnalysis
              api={API}
              onBulkAnalysisComplete={handleBulkAnalysisComplete}
            />
          )}
          {activePage === "analytics" && renderAnalytics()}
          {activePage === "performance" && renderPerformance()}
        </div>

        <footer className="main-footer">
          <span>Amazon Review Intelligence</span>
          <span>Powered by Machine Learning</span>
        </footer>
      </main>
    </div>
  );
}

function PageHeading({ eyebrow, title, description }) {
  return (
    <div className="welcome-section page-heading">
      <div>
        <span className="eyebrow">{eyebrow}</span>
        <h1>{title}</h1>
        <p>{description}</p>
      </div>
    </div>
  );
}

function StatCard({ icon, label, value, note, color }) {
  return (
    <section className="stat-card">
      <div className={`stat-icon ${color}`}>{icon}</div>
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      <div className="stat-note">{note}</div>
    </section>
  );
}

function EmptyState({ icon, title, description }) {
  return (
    <div className="empty-state">
      <div className="empty-icon">{icon}</div>
      <strong>{title}</strong>
      <p>{description}</p>
    </div>
  );
}

export default App;
