import React, { useState, useMemo, useEffect, useCallback, useRef } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  Cloud,
  Download,
  Edit3,
  FileText,
  FileUp,
  HeartPulse,
  LogOut,
  Plus,
  RefreshCw,
  RotateCcw,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Trash2,
  TrendingDown,
  TrendingUp,
  UserPlus,
  Users,
  X,
} from 'lucide-react';

// ============================================================================
// CONFIG & CONSTANTS
// ============================================================================
const getRuntimeApiBase = () => {
  if (typeof window !== 'undefined' && window.__MEDSAAR_API_BASE__) {
    return window.__MEDSAAR_API_BASE__;
  }
  if (typeof process !== 'undefined' && process.env && process.env.VITE_API_BASE_URL) {
    return process.env.VITE_API_BASE_URL;
  }
  return '';
};

const isDeployedHost = () => {
  if (typeof window === 'undefined' || !window.location) return false;
  const host = window.location.hostname || '';
  return host.endsWith('.web.app') || host.endsWith('.firebaseapp.com');
};

const ENV_API_BASE = getRuntimeApiBase();
const API_BASE = ENV_API_BASE || '/api';
const DEFAULT_MODE = ENV_API_BASE || isDeployedHost() ? 'LIVE' : 'DEMO';
const SOFT_DELETE_DAYS = 30;
const FIREBASE_SDK_VERSION = '10.14.1';

// ============================================================================
// FIREBASE PHONE AUTH LOADER (ZERO EXTRA NPM DEPS — AUTO-DISCOVERS HOSTING CONFIG)
// ============================================================================
let _firebaseAuthPromise = null;

const loadExternalScript = (src) =>
  new Promise((resolve, reject) => {
    if (typeof document === 'undefined') {
      reject(new Error('Browser environment required for Firebase Auth.'));
      return;
    }
    const existing = document.querySelector(`script[src="${src}"]`);
    if (existing) {
      if (existing.dataset.loaded === 'true') {
        resolve();
        return;
      }
      existing.addEventListener('load', () => resolve(), { once: true });
      existing.addEventListener('error', () => reject(new Error(`Failed to load ${src}`)), {
        once: true,
      });
      return;
    }
    const script = document.createElement('script');
    script.src = src;
    script.async = true;
    script.onload = () => {
      script.dataset.loaded = 'true';
      resolve();
    };
    script.onerror = () => reject(new Error(`Failed to load Firebase SDK script: ${src}`));
    document.head.appendChild(script);
  });

const resolveFirebaseWebConfig = async () => {
  // 1. Explicit runtime override via window.__FIREBASE_CONFIG__
  if (typeof window !== 'undefined' && window.__FIREBASE_CONFIG__?.apiKey) {
    return window.__FIREBASE_CONFIG__;
  }

  // 2. Automatic Firebase Hosting reserved config endpoint (works out-of-the-box on *.web.app)
  try {
    const res = await fetch('/__/firebase/init.json', { cache: 'no-store' });
    if (res.ok) {
      const cfg = await res.json();
      if (cfg && cfg.apiKey) return cfg;
    }
  } catch {
    // Fall through to env variables for localhost development
  }

  // 3. Environment variable fallback (for local Vite dev)
  if (typeof process !== 'undefined' && process.env && process.env.VITE_FIREBASE_API_KEY) {
    return {
      apiKey: process.env.VITE_FIREBASE_API_KEY,
      authDomain: process.env.VITE_FIREBASE_AUTH_DOMAIN,
      projectId: process.env.VITE_FIREBASE_PROJECT_ID,
      appId: process.env.VITE_FIREBASE_APP_ID,
    };
  }

  throw new Error(
    'Firebase web config not found. Deploy to Firebase Hosting (which serves /__/firebase/init.json automatically) or set window.__FIREBASE_CONFIG__.'
  );
};

const ensureFirebaseAuth = () => {
  if (_firebaseAuthPromise) return _firebaseAuthPromise;
  _firebaseAuthPromise = (async () => {
    const base = `https://www.gstatic.com/firebasejs/${FIREBASE_SDK_VERSION}`;
    await loadExternalScript(`${base}/firebase-app-compat.js`);
    await loadExternalScript(`${base}/firebase-auth-compat.js`);

    const fb = typeof window !== 'undefined' ? window.firebase : null;
    if (!fb || !fb.auth) {
      throw new Error('Firebase Auth SDK failed to initialize.');
    }

    if (!fb.apps || fb.apps.length === 0) {
      const config = await resolveFirebaseWebConfig();
      fb.initializeApp(config);
    }

    const auth = fb.auth();
    auth.useDeviceLanguage();
    return { firebase: fb, auth };
  })().catch((err) => {
    _firebaseAuthPromise = null;
    throw err;
  });
  return _firebaseAuthPromise;
};

const SOURCE_OPTIONS = [
  { value: 'SCAN_UPLOAD', label: 'Hard-Copy Scan / PDF Upload' },
  { value: 'ABDM_FHIR', label: 'ABDM / ABHA FHIR R4 Pull' },
  { value: 'PARTNER_1MG', label: 'Tata 1mg (Share-Sheet / PDF)' },
  { value: 'PARTNER_MEDIBUDDY', label: 'MediBuddy (Share-Sheet / PDF)' },
  { value: 'HOSPITAL_PORTAL', label: 'Hospital Portal Soft Copy' },
];

const MANDATORY_DISCLAIMER =
  'DISCLAIMER: AI-Generated Analytical Summary — Validate with a Verified Medical Practitioner. MedSaar does NOT diagnose diseases or recommend medications/dosages.';

const SPECIALIST_MAP = {
  HbA1c: 'Endocrinologist / Diabetologist',
  'Fasting Blood Glucose': 'Endocrinologist / General Physician',
  'LDL Cholesterol': 'Cardiologist / General Physician',
  TSH: 'Endocrinologist',
  Hemoglobin: 'Hematologist / General Physician',
  Creatinine: 'Nephrologist',
  'ALT (SGPT)': 'Gastroenterologist / Hepatologist',
  'Vitamin D (25-OH)': 'General Physician / Orthopedist',
};

// ============================================================================
// HELPERS: DATES, DEDUPLICATION, FUZZY MATCHING & TREND ENGINE
// ============================================================================
const addDaysIso = (baseDate, days) => {
  const d = new Date(baseDate.getTime() + days * 24 * 60 * 60 * 1000);
  return d.toISOString();
};

const getDaysUntilPurge = (purgeAfterIso) => {
  if (!purgeAfterIso) return SOFT_DELETE_DAYS;
  const diffMs = new Date(purgeAfterIso).getTime() - Date.now();
  return Math.max(0, Math.ceil(diffMs / (1000 * 60 * 60 * 24)));
};

const formatShortDate = (isoOrYmd) => {
  if (!isoOrYmd) return '—';
  const d = new Date(isoOrYmd);
  if (Number.isNaN(d.getTime())) return isoOrYmd;
  return d.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' });
};

const normalizeSourceKey = (sourceType, sourceName) => {
  const cleanName = (sourceName || sourceType || 'unknown')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, ' ')
    .trim();
  return `${(sourceType || 'SCAN_UPLOAD').toUpperCase()}::${cleanName}`;
};

const buildSourceDateDedupKey = (profileId, sourceType, sourceName, reportDate) =>
  `${profileId}::${normalizeSourceKey(sourceType, sourceName)}::${reportDate}`;

const computeTokenSimilarity = (a, b) => {
  const norm = (s) =>
    (s || '')
      .toLowerCase()
      .replace(/[^a-z0-9\s]/g, ' ')
      .split(/\s+/)
      .filter(Boolean)
      .sort()
      .join(' ');
  const s1 = norm(a);
  const s2 = norm(b);
  if (!s1 || !s2) return 0;
  if (s1 === s2) return 100;
  const m = s1.length;
  const n = s2.length;
  const dp = Array.from({ length: m + 1 }, () => Array(n + 1).fill(0));
  for (let i = 0; i <= m; i++) dp[i][0] = i;
  for (let j = 0; j <= n; j++) dp[0][j] = j;
  for (let i = 1; i <= m; i++) {
    for (let j = 1; j <= n; j++) {
      dp[i][j] =
        s1[i - 1] === s2[j - 1]
          ? dp[i - 1][j - 1]
          : 1 + Math.min(dp[i - 1][j], dp[i][j - 1], dp[i - 1][j - 1]);
    }
  }
  const maxLen = Math.max(m, n);
  return Number((((maxLen - dp[m][n]) / maxLen) * 100).toFixed(2));
};

const evaluateFlag = (value, refLow, refHigh) => {
  if (refLow != null && value < refLow) return 'LOW';
  if (refHigh != null && value > refHigh) return 'HIGH';
  return 'NORMAL';
};

/**
 * Deduplicates active reports and their biomarker observations based on (source, report_date).
 * If two active reports for the same profile share the exact same source + report_date,
 * observations are merged by (loinc_code / parameter) keeping the newest entry so charts never double-count.
 */
function deduplicateActiveReports(reports) {
  const activeReports = reports.filter((r) => !r.deleted_at);
  const bySourceDate = new Map();
  let duplicateReportsCollapsed = 0;
  let duplicateObservationsSkipped = 0;

  const sorted = [...activeReports].sort(
    (a, b) =>
      new Date(a.created_at || a.report_date).getTime() -
      new Date(b.created_at || b.report_date).getTime()
  );

  for (const rep of sorted) {
    const dedupKey = buildSourceDateDedupKey(
      rep.profile_id,
      rep.source_type,
      rep.source_name,
      rep.report_date
    );

    if (!bySourceDate.has(dedupKey)) {
      const obsMap = new Map();
      for (const obs of rep.observations || []) {
        const paramKey = (obs.loinc_code || obs.parameter || '').toLowerCase().trim();
        if (!paramKey) continue;
        if (obsMap.has(paramKey)) duplicateObservationsSkipped += 1;
        obsMap.set(paramKey, {
          ...obs,
          report_id: rep.report_id,
          report_date: rep.report_date,
          source_type: rep.source_type,
          source_name: rep.source_name,
        });
      }
      bySourceDate.set(dedupKey, {
        ...rep,
        dedup_key: dedupKey,
        merged_report_ids: [rep.report_id],
        obsMap,
      });
    } else {
      duplicateReportsCollapsed += 1;
      const existing = bySourceDate.get(dedupKey);
      existing.merged_report_ids.push(rep.report_id);
      for (const obs of rep.observations || []) {
        const paramKey = (obs.loinc_code || obs.parameter || '').toLowerCase().trim();
        if (!paramKey) continue;
        if (existing.obsMap.has(paramKey)) duplicateObservationsSkipped += 1;
        existing.obsMap.set(paramKey, {
          ...obs,
          report_id: rep.report_id,
          report_date: rep.report_date,
          source_type: rep.source_type,
          source_name: rep.source_name,
        });
      }
    }
  }

  const deduplicatedReports = Array.from(bySourceDate.values()).map((entry) => ({
    ...entry,
    observations: Array.from(entry.obsMap.values()),
  }));

  const flatObservations = deduplicatedReports.flatMap((r) => r.observations);

  return {
    deduplicatedReports,
    flatObservations,
    duplicateReportsCollapsed,
    duplicateObservationsSkipped,
  };
}

function buildLongitudinalAnalytics(flatObservations) {
  const byParam = new Map();
  for (const obs of flatObservations) {
    const key = obs.parameter;
    if (!key) continue;
    if (!byParam.has(key)) byParam.set(key, []);
    byParam.get(key).push(obs);
  }

  const parameters = [];
  const persistentAlerts = [];

  for (const [paramName, list] of byParam.entries()) {
    const sorted = [...list].sort(
      (a, b) => new Date(a.report_date).getTime() - new Date(b.report_date).getTime()
    );
    const enriched = sorted.map((item) => ({
      ...item,
      value: Number(item.value),
      flag: item.flag || evaluateFlag(Number(item.value), item.ref_low, item.ref_high),
    }));

    const latest = enriched[enriched.length - 1];
    const prev = enriched.length > 1 ? enriched[enriched.length - 2] : null;
    let direction = 'Baseline';
    if (prev) {
      const delta = Number((latest.value - prev.value).toFixed(2));
      if (delta > 0) direction = `Rising (+${delta})`;
      else if (delta < 0) direction = `Falling (${delta})`;
      else direction = 'Stable (0)';
    }

    let consecutiveAbnormal = 0;
    for (let i = enriched.length - 1; i >= 0; i--) {
      if (enriched[i].flag !== 'NORMAL') consecutiveAbnormal += 1;
      else break;
    }

    parameters.push({
      parameter: paramName,
      loinc_code: latest.loinc_code || '—',
      unit: latest.unit || '',
      ref_low: latest.ref_low,
      ref_high: latest.ref_high,
      latest_value: latest.value,
      latest_date: latest.report_date,
      latest_flag: latest.flag,
      trend_direction: direction,
      consecutive_abnormal: consecutiveAbnormal,
      history: enriched,
    });

    if (consecutiveAbnormal >= 2) {
      const specialist = SPECIALIST_MAP[paramName] || 'General Physician';
      persistentAlerts.push({
        parameter: paramName,
        consecutive_count: consecutiveAbnormal,
        latest_value: `${latest.value} ${latest.unit || ''}`,
        ref_range: `${latest.ref_low ?? '—'} – ${latest.ref_high ?? '—'} ${latest.unit || ''}`,
        flag: latest.flag,
        suggested_specialist: specialist,
        note: `${paramName} has been consistently ${latest.flag.toLowerCase()} across ${consecutiveAbnormal} consecutive reports (latest: ${latest.value} ${latest.unit || ''}). Consider consulting a ${specialist} for clinical evaluation.`,
      });
    }
  }

  parameters.sort((a, b) => {
    const score = (f) => (f === 'NORMAL' ? 1 : 0);
    return score(a.latest_flag) - score(b.latest_flag) || a.parameter.localeCompare(b.parameter);
  });

  return { parameters, persistentAlerts };
}

// ============================================================================
// INITIAL DEMO SEED DATA
// ============================================================================
const SEED_PROFILES = [
  {
    profile_id: 'PRF-44D33E47',
    full_name: 'Rajesh Kumar Sharma',
    age: 54,
    gender: 'male',
    abha_address: 'rajesh.sharma@abdm',
    is_default: true,
    is_minor: false,
    parental_consent: false,
    deleted_at: null,
    purge_after: null,
  },
  {
    profile_id: 'PRF-9B21C80A',
    full_name: 'Sradhanjali Behera',
    age: 48,
    gender: 'female',
    abha_address: 'sradhanjali.b@abdm',
    is_default: false,
    is_minor: false,
    parental_consent: false,
    deleted_at: null,
    purge_after: null,
  },
];

const SEED_REPORTS = [
  {
    report_id: 'RPT-ABDM-202607',
    profile_id: 'PRF-44D33E47',
    source_type: 'ABDM_FHIR',
    source_name: 'Apollo Diagnostics (ABDM HIP)',
    report_date: '2026-07-14',
    file_name: 'FHIR_DiagnosticReport_Jul2026.json',
    created_at: '2026-07-14T10:15:00Z',
    deleted_at: null,
    purge_after: null,
    deleted_with_profile: false,
    observations: [
      { loinc_code: '4548-4', parameter: 'HbA1c', value: 6.4, unit: '%', ref_low: 4.0, ref_high: 5.6 },
      { loinc_code: '1558-6', parameter: 'Fasting Blood Glucose', value: 118, unit: 'mg/dL', ref_low: 70, ref_high: 99 },
      { loinc_code: '13457-7', parameter: 'LDL Cholesterol', value: 124, unit: 'mg/dL', ref_low: 0, ref_high: 100 },
      { loinc_code: '718-7', parameter: 'Hemoglobin', value: 14.3, unit: 'g/dL', ref_low: 13.0, ref_high: 17.0 },
    ],
  },
  {
    report_id: 'RPT-1MG-202610',
    profile_id: 'PRF-44D33E47',
    source_type: 'PARTNER_1MG',
    source_name: 'Tata 1mg Labs',
    report_date: '2026-10-12',
    file_name: '1mg_FullBody_Oct2026.pdf',
    created_at: '2026-10-12T12:00:00Z',
    deleted_at: null,
    purge_after: null,
    deleted_with_profile: false,
    observations: [
      { loinc_code: '4548-4', parameter: 'HbA1c', value: 6.8, unit: '%', ref_low: 4.0, ref_high: 5.6 },
      { loinc_code: '1558-6', parameter: 'Fasting Blood Glucose', value: 131, unit: 'mg/dL', ref_low: 70, ref_high: 99 },
      { loinc_code: '13457-7', parameter: 'LDL Cholesterol', value: 138, unit: 'mg/dL', ref_low: 0, ref_high: 100 },
      { loinc_code: '718-7', parameter: 'Hemoglobin', value: 14.1, unit: 'g/dL', ref_low: 13.0, ref_high: 17.0 },
      { loinc_code: '3016-3', parameter: 'TSH', value: 2.9, unit: 'uIU/mL', ref_low: 0.4, ref_high: 4.5 },
    ],
  },
  {
    report_id: 'RPT-SCAN-202612',
    profile_id: 'PRF-44D33E47',
    source_type: 'SCAN_UPLOAD',
    source_name: 'Dr. Lal PathLabs',
    report_date: '2026-12-10',
    file_name: 'LalPath_Quarterly_Dec2026.pdf',
    created_at: '2026-12-10T09:30:00Z',
    deleted_at: null,
    purge_after: null,
    deleted_with_profile: false,
    observations: [
      { loinc_code: '4548-4', parameter: 'HbA1c', value: 7.1, unit: '%', ref_low: 4.0, ref_high: 5.6 },
      { loinc_code: '1558-6', parameter: 'Fasting Blood Glucose', value: 142, unit: 'mg/dL', ref_low: 70, ref_high: 99 },
      { loinc_code: '13457-7', parameter: 'LDL Cholesterol', value: 146, unit: 'mg/dL', ref_low: 0, ref_high: 100 },
      { loinc_code: '718-7', parameter: 'Hemoglobin', value: 13.9, unit: 'g/dL', ref_low: 13.0, ref_high: 17.0 },
      { loinc_code: '1989-3', parameter: 'Vitamin D (25-OH)', value: 21.4, unit: 'ng/mL', ref_low: 30, ref_high: 100 },
    ],
  },
  {
    report_id: 'RPT-OLD-SOFTDEL',
    profile_id: 'PRF-44D33E47',
    source_type: 'PARTNER_MEDIBUDDY',
    source_name: 'MediBuddy Diagnostics',
    report_date: '2026-08-22',
    file_name: 'MediBuddy_BlurryScan_Aug2026.pdf',
    created_at: '2026-08-22T14:20:00Z',
    deleted_at: addDaysIso(new Date(), -3),
    purge_after: addDaysIso(new Date(), 27),
    deleted_with_profile: false,
    observations: [
      { loinc_code: '4548-4', parameter: 'HbA1c', value: 6.5, unit: '%', ref_low: 4.0, ref_high: 5.6 },
    ],
  },
  {
    report_id: 'RPT-SB-202611',
    profile_id: 'PRF-9B21C80A',
    source_type: 'SCAN_UPLOAD',
    source_name: 'SRL Diagnostics',
    report_date: '2026-11-18',
    file_name: 'RLS_Thyroid_CBC_Nov2026.pdf',
    created_at: '2026-11-18T08:40:00Z',
    deleted_at: null,
    purge_after: null,
    deleted_with_profile: false,
    observations: [
      { loinc_code: '3016-3', parameter: 'TSH', value: 5.8, unit: 'uIU/mL', ref_low: 0.4, ref_high: 4.5 },
      { loinc_code: '718-7', parameter: 'Hemoglobin', value: 11.4, unit: 'g/dL', ref_low: 12.0, ref_high: 15.5 },
    ],
  },
];

// ============================================================================
// LIGHTWEIGHT SVG LONGITUDINAL TREND CHART (ZERO EXTERNAL CHART DEPS)
// ============================================================================
function TrendLineChart({ param }) {
  const history = param.history || [];
  if (history.length === 0) return null;

  const width = 580;
  const height = 210;
  const padL = 48;
  const padR = 24;
  const padT = 20;
  const padB = 34;

  const vals = history.map((h) => h.value);
  if (param.ref_low != null) vals.push(param.ref_low);
  if (param.ref_high != null) vals.push(param.ref_high);
  const rawMin = Math.min(...vals);
  const rawMax = Math.max(...vals);
  const spread = Math.max(rawMax - rawMin, 1);
  const minY = rawMin - spread * 0.18;
  const maxY = rawMax + spread * 0.18;

  const mapY = (v) => padT + ((maxY - v) / (maxY - minY)) * (height - padT - padB);
  const mapX = (idx) =>
    history.length === 1
      ? padL + (width - padL - padR) / 2
      : padL + (idx / (history.length - 1)) * (width - padL - padR);

  const refBandTop = param.ref_high != null ? mapY(param.ref_high) : padT;
  const refBandBottom = param.ref_low != null ? mapY(param.ref_low) : height - padB;
  const pathPoints = history.map((h, i) => `${mapX(i)},${mapY(h.value)}`).join(' ');

  return (
    <div className="w-full overflow-x-auto">
      <svg viewBox={`0 0 ${width} ${height}`} className="w-full max-w-full h-52 select-none">
        {/* Reference Allowable Band */}
        <rect
          x={padL}
          y={Math.min(refBandTop, refBandBottom)}
          width={width - padL - padR}
          height={Math.max(4, Math.abs(refBandBottom - refBandTop))}
          fill="#dcfce7"
          opacity="0.65"
          rx="4"
        />
        <text
          x={width - padR - 4}
          y={Math.min(refBandTop, refBandBottom) + 12}
          textAnchor="end"
          fontSize="10"
          fill="#15803d"
          fontWeight="600"
        >
          Allowable Range ({param.ref_low ?? '—'}–{param.ref_high ?? '—'} {param.unit})
        </text>

        {/* Grid & Y labels */}
        {[minY, (minY + maxY) / 2, maxY].map((tick, idx) => (
          <g key={idx}>
            <line
              x1={padL}
              y1={mapY(tick)}
              x2={width - padR}
              y2={mapY(tick)}
              stroke="#e2e8f0"
              strokeDasharray="3 3"
            />
            <text x={padL - 8} y={mapY(tick) + 3} textAnchor="end" fontSize="10" fill="#64748b">
              {tick.toFixed(1)}
            </text>
          </g>
        ))}

        {/* Trend polyline */}
        {history.length > 1 && (
          <polyline
            fill="none"
            stroke="#2563eb"
            strokeWidth="2.5"
            strokeLinecap="round"
            strokeLinejoin="round"
            points={pathPoints}
          />
        )}

        {/* Data points */}
        {history.map((h, i) => {
          const cx = mapX(i);
          const cy = mapY(h.value);
          const abnormal = h.flag !== 'NORMAL';
          return (
            <g key={`${h.report_id}-${i}`}>
              <circle
                cx={cx}
                cy={cy}
                r={abnormal ? 6 : 5}
                fill={abnormal ? '#dc2626' : '#2563eb'}
                stroke="#ffffff"
                strokeWidth="2"
              />
              <text
                x={cx}
                y={cy - 10}
                textAnchor="middle"
                fontSize="11"
                fontWeight="700"
                fill={abnormal ? '#b91c1c' : '#1e3a8a'}
              >
                {h.value}
              </text>
              <text x={cx} y={height - 14} textAnchor="middle" fontSize="10" fill="#475569">
                {formatShortDate(h.report_date)}
              </text>
              <text x={cx} y={height - 3} textAnchor="middle" fontSize="9" fill="#94a3b8">
                {(h.source_name || '').slice(0, 14)}
              </text>
            </g>
          );
        })}
      </svg>
    </div>
  );
}

// ============================================================================
// MAIN APPLICATION
// ============================================================================
export default function App() {
  // Automatically default to LIVE mode on Firebase Hosting or when an API base is configured
  const [mode, setMode] = useState(DEFAULT_MODE);
  const [token, setToken] = useState(null);
  const [mobile, setMobile] = useState('+919876543210');
  const [otp, setOtp] = useState(DEFAULT_MODE === 'LIVE' ? '' : '123456');
  const [devOtpHint, setDevOtpHint] = useState('');
  const [otpNotice, setOtpNotice] = useState('');
  const [otpSending, setOtpSending] = useState(false);
  const [verifyingOtp, setVerifyingOtp] = useState(false);
  const [resendCooldown, setResendCooldown] = useState(0);
  const [otpSent, setOtpSent] = useState(false);
  const [authError, setAuthError] = useState('');

  // Firebase Phone Auth refs (invisible reCAPTCHA + confirmationResult)
  const recaptchaContainerRef = useRef(null);
  const recaptchaVerifierRef = useRef(null);
  const firebaseConfirmRef = useRef(null);

  // Core clinical vault state (Profiles & Reports)
  const [profiles, setProfiles] = useState(DEFAULT_MODE === 'LIVE' ? [] : SEED_PROFILES);
  const [reports, setReports] = useState(DEFAULT_MODE === 'LIVE' ? [] : SEED_REPORTS);
  const [selectedProfileId, setSelectedProfileId] = useState(
    DEFAULT_MODE === 'LIVE' ? null : SEED_PROFILES[0].profile_id
  );
  const [loadingReports, setLoadingReports] = useState(false);

  // Navigation & UI filters
  const [activeTab, setActiveTab] = useState('ANALYTICS'); // ANALYTICS | REPORTS | UPLOAD_ABDM
  const [selectedParamName, setSelectedParamName] = useState('HbA1c');
  const [showDeletedReports, setShowDeletedReports] = useState(true);
  const [toast, setToast] = useState(null);

  // Modals: Profile Create/Edit, Soft-Delete Confirmation, 75% HITL Profile Confirm
  const [profileModal, setProfileModal] = useState(null);
  const [confirmModal, setConfirmModal] = useState(null);
  const [hitlModal, setHitlModal] = useState(null);

  // Upload & ABHA Live Pull state
  const [uploadSourceType, setUploadSourceType] = useState('SCAN_UPLOAD');
  const [uploadSourceName, setUploadSourceName] = useState('Dr. Lal PathLabs');
  const [uploadReportDate, setUploadReportDate] = useState('2026-12-10');
  const [uploadPatientName, setUploadPatientName] = useState('Rajesh K. Sharma');
  const [uploadFile, setUploadFile] = useState(null);
  const [uploadFileName, setUploadFileName] = useState('');
  const [uploadBusy, setUploadBusy] = useState(false);
  const [uploadBanner, setUploadBanner] = useState(null);

  // ABHA V3 Live Pull state
  const [abdmMode, setAbdmMode] = useState(DEFAULT_MODE === 'LIVE' ? 'LIVE_V3' : 'SANDBOX'); // SANDBOX | LIVE_V3
  const [abdmBusy, setAbdmBusy] = useState(false);
  const [abdmCheckingConsent, setAbdmCheckingConsent] = useState(false);
  const [abdmResult, setAbdmResult] = useState(null);
  const [abdmConsentState, setAbdmConsentState] = useState(null);

  const showToast = useCallback((message, tone = 'info') => {
    setToast({ message, tone });
    setTimeout(() => setToast(null), 5000);
  }, []);

  // Always enforce LIVE_V3 ABDM mode when connected to Live API (never show Sandbox Baseline)
  useEffect(() => {
    if (mode === 'LIVE') {
      setAbdmMode('LIVE_V3');
    }
  }, [mode]);

  // Countdown timer for SMS OTP resend button
  useEffect(() => {
    if (resendCooldown <= 0) return undefined;
    const timer = setTimeout(() => setResendCooldown((c) => Math.max(0, c - 1)), 1000);
    return () => clearTimeout(timer);
  }, [resendCooldown]);

  const resetRecaptcha = useCallback(() => {
    if (recaptchaVerifierRef.current) {
      try {
        recaptchaVerifierRef.current.clear();
      } catch {
        // Ignore cleanup errors if DOM already unmounted
      }
      recaptchaVerifierRef.current = null;
    }
    if (recaptchaContainerRef.current) {
      recaptchaContainerRef.current.innerHTML = '';
    }
  }, []);

  useEffect(() => () => resetRecaptcha(), [resetRecaptcha]);

  // Fetch active and soft-deleted reports for the selected profile in LIVE mode
  const fetchLiveReportsForProfile = useCallback(
    async (profileId, overrideToken = null) => {
      const authToken = overrideToken || token;
      if (mode !== 'LIVE' || !authToken || !profileId) return;
      setLoadingReports(true);
      try {
        const res = await fetch(
          `${API_BASE}/v1/profiles/${profileId}/reports?include_deleted=true`,
          {
            headers: { Authorization: `Bearer ${authToken}` },
            cache: 'no-store',
          }
        );
        if (!res.ok) {
          const errBody = await res.json().catch(() => ({}));
          throw new Error(errBody.detail || `HTTP ${res.status}`);
        }
        const data = await res.json();
        const fetched = data.reports || [];
        setReports((prev) => [
          ...prev.filter((r) => r.profile_id !== profileId),
          ...fetched,
        ]);
      } catch (err) {
        showToast(`Could not load reports: ${err.message}`, 'error');
      } finally {
        setLoadingReports(false);
      }
    },
    [mode, token, showToast]
  );

  useEffect(() => {
    if (mode === 'LIVE' && token && selectedProfileId) {
      fetchLiveReportsForProfile(selectedProfileId, token);
    }
  }, [mode, token, selectedProfileId, fetchLiveReportsForProfile]);

  const selectedProfile = useMemo(
    () => profiles.find((p) => p.profile_id === selectedProfileId) || profiles[0] || null,
    [profiles, selectedProfileId]
  );

  const activeProfiles = useMemo(() => profiles.filter((p) => !p.deleted_at), [profiles]);
  const deletedProfiles = useMemo(() => profiles.filter((p) => Boolean(p.deleted_at)), [profiles]);

  const profileReports = useMemo(
    () =>
      reports
        .filter((r) => r.profile_id === selectedProfile?.profile_id)
        .sort((a, b) => new Date(b.report_date).getTime() - new Date(a.report_date).getTime()),
    [reports, selectedProfile]
  );

  const dedupSummary = useMemo(() => {
    if (!selectedProfile || selectedProfile.deleted_at) {
      return {
        deduplicatedReports: [],
        flatObservations: [],
        duplicateReportsCollapsed: 0,
        duplicateObservationsSkipped: 0,
      };
    }
    return deduplicateActiveReports(profileReports);
  }, [profileReports, selectedProfile]);

  const analytics = useMemo(
    () => buildLongitudinalAnalytics(dedupSummary.flatObservations),
    [dedupSummary.flatObservations]
  );

  const activeParam = useMemo(() => {
    if (!analytics.parameters.length) return null;
    return (
      analytics.parameters.find((p) => p.parameter === selectedParamName) ||
      analytics.parameters[0]
    );
  }, [analytics.parameters, selectedParamName]);

  // ============================================================================
  // AUTH HANDLERS (FIREBASE PHONE AUTH IN LIVE MODE + DEMO MODE FALLBACK)
  // ============================================================================
  const handleSendOtp = async () => {
    setAuthError('');
    setDevOtpHint('');
    setOtpNotice('');
    if (!/^\+91[6-9]\d{9}$/.test(mobile.trim())) {
      setAuthError('Enter a valid Indian mobile number in +91XXXXXXXXXX format.');
      return;
    }
    if (mode === 'LIVE') {
      setOtpSending(true);
      try {
        const { firebase, auth } = await ensureFirebaseAuth();
        resetRecaptcha();

        const containerEl = recaptchaContainerRef.current;
        if (!containerEl) {
          throw new Error('reCAPTCHA container not ready. Please try again.');
        }

        const verifier = new firebase.auth.RecaptchaVerifier(containerEl, {
          size: 'invisible',
          'expired-callback': () => {
            setAuthError('Verification check expired. Please click Resend SMS OTP.');
          },
        });
        recaptchaVerifierRef.current = verifier;
        await verifier.render();

        const confirmationResult = await auth.signInWithPhoneNumber(mobile.trim(), verifier);
        firebaseConfirmRef.current = confirmationResult;

        setOtp('');
        const masked = `${mobile.slice(0, 5)}XXXXX${mobile.slice(-2)}`;
        setOtpNotice(
          `6-digit OTP sent via Firebase Phone Auth SMS to ${masked}. Valid for 5 minutes.`
        );
        setResendCooldown(30);
        setOtpSent(true);
      } catch (err) {
        resetRecaptcha();
        const code = err?.code || '';
        if (code === 'auth/too-many-requests') {
          setAuthError('Too many SMS requests for this number. Please wait a few minutes and try again.');
        } else if (code === 'auth/operation-not-allowed') {
          setAuthError(
            'Phone sign-in is not enabled yet in Firebase Console (Authentication -> Sign-in method -> Phone).'
          );
        } else if (code === 'auth/billing-not-enabled') {
          setAuthError(
            'Firebase Phone SMS requires Blaze billing (or add a Test Phone Number in Firebase Console -> Authentication -> Phone).'
          );
        } else if (code === 'auth/unauthorized-domain') {
          setAuthError(
            'This domain is not authorized in Firebase Console (Authentication -> Settings -> Authorized domains).'
          );
        } else {
          setAuthError(err?.message || 'Failed to send SMS OTP via Firebase Auth.');
        }
      } finally {
        setOtpSending(false);
      }
      return;
    }
    setOtp('123456');
    setOtpNotice('Interactive Demo mode active — use 123456 to sign in.');
    setOtpSent(true);
  };

  const handleVerifyOtp = async (startFresh = false) => {
    setAuthError('');
    if (mode === 'LIVE') {
      if (!/^\d{6}$/.test(otp.trim())) {
        setAuthError('Enter the 6-digit OTP received via SMS on your mobile phone.');
        return;
      }
      if (!firebaseConfirmRef.current) {
        setAuthError('OTP session expired. Please click Resend SMS OTP.');
        return;
      }
      setVerifyingOtp(true);
      try {
        // 1. Confirm 6-digit SMS code with Firebase Auth and obtain signed ID Token
        const userCredential = await firebaseConfirmRef.current.confirm(otp.trim());
        const firebaseIdToken = await userCredential.user.getIdToken(true);

        // 2. Exchange verified Firebase ID Token for MedSaar Zero-PII session JWT
        const res = await fetch(`${API_BASE}/v1/auth/firebase-login`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id_token: firebaseIdToken }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(data.detail || 'Backend verification of Firebase login failed.');
        }

        resetRecaptcha();
        firebaseConfirmRef.current = null;
        setToken(data.access_token);
        setReports([]);

        const listRes = await fetch(`${API_BASE}/v1/profiles?include_deleted=true`, {
          headers: { Authorization: `Bearer ${data.access_token}` },
          cache: 'no-store',
        });
        if (listRes.ok) {
          const listData = await listRes.json();
          const fetchedProfiles = listData.profiles || [];
          setProfiles(fetchedProfiles);
          if (fetchedProfiles.length > 0) {
            const firstId = fetchedProfiles[0].profile_id;
            setSelectedProfileId(firstId);
            await fetchLiveReportsForProfile(firstId, data.access_token);
          } else {
            setSelectedProfileId(null);
            openCreateProfileModal(true);
          }
        }
        return;
      } catch (err) {
        const code = err?.code || '';
        if (code === 'auth/invalid-verification-code') {
          setAuthError('Invalid 6-digit OTP. Please check the SMS and try again.');
        } else if (code === 'auth/code-expired') {
          setAuthError('OTP has expired. Please click Resend SMS OTP.');
        } else {
          setAuthError(err?.message || 'OTP verification failed.');
        }
        return;
      } finally {
        setVerifyingOtp(false);
      }
    }

    setToken('demo-jwt-token');
    if (startFresh) {
      setProfiles([]);
      setReports([]);
      setSelectedProfileId(null);
      openCreateProfileModal(true);
    } else {
      setProfiles(SEED_PROFILES);
      setReports(SEED_REPORTS);
      setSelectedProfileId(SEED_PROFILES[0].profile_id);
    }
  };

  // ============================================================================
  // PROFILE CREATE / EDIT / SOFT-DELETE / RESTORE
  // ============================================================================
  const openCreateProfileModal = (isMandatory = false) => {
    setProfileModal({
      mode: 'CREATE',
      isMandatory,
      data: {
        full_name: '',
        age: 35,
        gender: 'male',
        abha_address: '',
        parental_consent: false,
      },
    });
  };

  const openEditProfileModal = (prof) => {
    setProfileModal({
      mode: 'EDIT',
      isMandatory: false,
      data: {
        profile_id: prof.profile_id,
        full_name: prof.full_name,
        age: prof.age,
        gender: prof.gender,
        abha_address: prof.abha_address || '',
        parental_consent: Boolean(prof.parental_consent),
      },
    });
  };

  const handleSaveProfile = async (e) => {
    e.preventDefault();
    const d = profileModal.data;
    if (!d.full_name.trim()) {
      showToast('Full name is required.', 'error');
      return;
    }
    const numericAge = Number(d.age);
    if (numericAge < 18 && !d.parental_consent) {
      showToast(
        'DPDP Rules 2025: Verifiable parental consent is required for age under 18.',
        'error'
      );
      return;
    }

    if (profileModal.mode === 'CREATE') {
      let newId = `PRF-${Math.random().toString(16).slice(2, 10).toUpperCase()}`;
      if (mode === 'LIVE') {
        try {
          const res = await fetch(`${API_BASE}/v1/profiles`, {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              Authorization: `Bearer ${token}`,
            },
            body: JSON.stringify({
              full_name: d.full_name.trim(),
              age: numericAge,
              gender: d.gender,
              abha_address: d.abha_address.trim() || null,
              parental_consent_verified: d.parental_consent,
            }),
          });
          const body = await res.json();
          if (!res.ok) throw new Error(body.detail || 'Could not create profile');
          newId = body.profile_id;
        } catch (err) {
          showToast(err.message, 'error');
          return;
        }
      }
      const created = {
        profile_id: newId,
        full_name: d.full_name.trim(),
        age: numericAge,
        gender: d.gender,
        abha_address: d.abha_address.trim(),
        is_default: activeProfiles.length === 0,
        is_minor: numericAge < 18,
        parental_consent: d.parental_consent,
        deleted_at: null,
        purge_after: null,
      };
      setProfiles((prev) => [...prev, created]);
      setSelectedProfileId(created.profile_id);
      setProfileModal(null);
      showToast(`Profile ${created.profile_id} created.`, 'success');
    } else {
      if (mode === 'LIVE') {
        try {
          const res = await fetch(`${API_BASE}/v1/profiles/${d.profile_id}`, {
            method: 'PATCH',
            headers: {
              'Content-Type': 'application/json',
              Authorization: `Bearer ${token}`,
            },
            body: JSON.stringify({
              full_name: d.full_name.trim(),
              age: numericAge,
              gender: d.gender,
              abha_address: d.abha_address.trim() || null,
              parental_consent_verified: d.parental_consent,
            }),
          });
          if (!res.ok) {
            const body = await res.json().catch(() => ({}));
            throw new Error(body.detail || 'Failed to update profile');
          }
        } catch (err) {
          showToast(err.message, 'error');
          return;
        }
      }
      setProfiles((prev) =>
        prev.map((p) =>
          p.profile_id === d.profile_id
            ? {
                ...p,
                full_name: d.full_name.trim(),
                age: numericAge,
                gender: d.gender,
                abha_address: d.abha_address.trim(),
                is_minor: numericAge < 18,
                parental_consent: d.parental_consent,
              }
            : p
        )
      );
      setProfileModal(null);
      showToast(`Profile ${d.profile_id} updated.`, 'success');
    }
  };

  const executeConfirmedDelete = async () => {
    if (!confirmModal) return;
    const now = new Date();
    let deletedAtIso = now.toISOString();
    let purgeAfterIso = addDaysIso(now, SOFT_DELETE_DAYS);

    if (confirmModal.type === 'PROFILE') {
      const targetId = confirmModal.target.profile_id;
      if (mode === 'LIVE') {
        try {
          const res = await fetch(`${API_BASE}/v1/profiles/${targetId}`, {
            method: 'DELETE',
            headers: { Authorization: `Bearer ${token}` },
          });
          const body = await res.json().catch(() => ({}));
          if (!res.ok) throw new Error(body.detail || 'Failed to soft-delete profile');
          if (body.deleted_at) deletedAtIso = body.deleted_at;
          if (body.purge_after) purgeAfterIso = body.purge_after;
        } catch (err) {
          showToast(err.message, 'error');
          setConfirmModal(null);
          return;
        }
      }

      setProfiles((prev) =>
        prev.map((p) =>
          p.profile_id === targetId
            ? { ...p, deleted_at: deletedAtIso, purge_after: purgeAfterIso }
            : p
        )
      );
      setReports((prev) =>
        prev.map((r) =>
          r.profile_id === targetId && !r.deleted_at
            ? {
                ...r,
                deleted_at: deletedAtIso,
                purge_after: purgeAfterIso,
                deleted_with_profile: true,
              }
            : r
        )
      );
      showToast(
        `Profile ${targetId} soft-deleted. You can restore it within ${SOFT_DELETE_DAYS} days (before ${formatShortDate(
          purgeAfterIso
        )}).`,
        'warning'
      );
    } else if (confirmModal.type === 'REPORT') {
      const targetId = confirmModal.target.report_id;
      if (mode === 'LIVE') {
        try {
          const res = await fetch(`${API_BASE}/v1/reports/${targetId}`, {
            method: 'DELETE',
            headers: { Authorization: `Bearer ${token}` },
          });
          const body = await res.json().catch(() => ({}));
          if (!res.ok) throw new Error(body.detail || 'Failed to soft-delete report');
          if (body.deleted_at) deletedAtIso = body.deleted_at;
          if (body.purge_after) purgeAfterIso = body.purge_after;
        } catch (err) {
          showToast(err.message, 'error');
          setConfirmModal(null);
          return;
        }
      }

      setReports((prev) =>
        prev.map((r) =>
          r.report_id === targetId
            ? {
                ...r,
                deleted_at: deletedAtIso,
                purge_after: purgeAfterIso,
                deleted_with_profile: false,
              }
            : r
        )
      );
      showToast(
        `Report ${targetId} soft-deleted & excluded from trends. Restore within ${SOFT_DELETE_DAYS} days.`,
        'warning'
      );
    }
    setConfirmModal(null);
  };

  const handleRestoreProfile = async (profileId) => {
    if (mode === 'LIVE') {
      try {
        const res = await fetch(`${API_BASE}/v1/profiles/${profileId}/restore`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail || 'Restore failed (30-day window may have expired)');
        }
      } catch (err) {
        showToast(err.message, 'error');
        return;
      }
    }

    setProfiles((prev) =>
      prev.map((p) =>
        p.profile_id === profileId ? { ...p, deleted_at: null, purge_after: null } : p
      )
    );
    setReports((prev) =>
      prev.map((r) =>
        r.profile_id === profileId && r.deleted_with_profile
          ? { ...r, deleted_at: null, purge_after: null, deleted_with_profile: false }
          : r
      )
    );
    setSelectedProfileId(profileId);
    if (mode === 'LIVE') {
      fetchLiveReportsForProfile(profileId);
    }
    showToast(`Profile ${profileId} and its linked reports restored!`, 'success');
  };

  const handleRestoreReport = async (report) => {
    const parentProf = profiles.find((p) => p.profile_id === report.profile_id);
    if (parentProf?.deleted_at) {
      showToast('Restore the parent profile first before restoring this report.', 'error');
      return;
    }

    if (mode === 'LIVE') {
      try {
        const res = await fetch(`${API_BASE}/v1/reports/${report.report_id}/restore`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}` },
        });
        if (!res.ok) {
          const err = await res.json().catch(() => ({}));
          throw new Error(err.detail || 'Could not restore report');
        }
      } catch (err) {
        showToast(err.message, 'error');
        return;
      }
    }

    setReports((prev) =>
      prev.map((r) =>
        r.report_id === report.report_id
          ? { ...r, deleted_at: null, purge_after: null, deleted_with_profile: false }
          : r
      )
    );
    showToast(`Report ${report.report_id} restored and synced into Longitudinal Trends.`, 'success');
  };

  // ============================================================================
  // INGESTION WITH SOURCE + DATE DEDUPLICATION & 75% FUZZY HITL GATE
  // ============================================================================
  const ingestReportWithDedup = (targetProfileId, incomingReport) => {
    const incomingKey = buildSourceDateDedupKey(
      targetProfileId,
      incomingReport.source_type,
      incomingReport.source_name,
      incomingReport.report_date
    );

    const existingActive = reports.find(
      (r) =>
        !r.deleted_at &&
        buildSourceDateDedupKey(r.profile_id, r.source_type, r.source_name, r.report_date) ===
          incomingKey
    );

    if (existingActive) {
      const mergedObsMap = new Map();
      for (const obs of existingActive.observations) {
        mergedObsMap.set((obs.loinc_code || obs.parameter).toLowerCase(), obs);
      }
      let addedCount = 0;
      let skippedCount = 0;
      for (const obs of incomingReport.observations) {
        const k = (obs.loinc_code || obs.parameter).toLowerCase();
        if (mergedObsMap.has(k)) {
          skippedCount += 1;
          mergedObsMap.set(k, obs);
        } else {
          addedCount += 1;
          mergedObsMap.set(k, obs);
        }
      }

      setReports((prev) =>
        prev.map((r) =>
          r.report_id === existingActive.report_id
            ? {
                ...r,
                observations: Array.from(mergedObsMap.values()),
                deduplicated_merges: (r.deduplicated_merges || 0) + 1,
                created_at: new Date().toISOString(),
              }
            : r
        )
      );

      return {
        deduplicated: true,
        reportId: existingActive.report_id,
        addedCount,
        skippedCount,
        dedupKey: incomingKey,
      };
    }

    const finalReport = {
      ...incomingReport,
      profile_id: targetProfileId,
      created_at: new Date().toISOString(),
      deleted_at: null,
      purge_after: null,
      deleted_with_profile: false,
    };
    setReports((prev) => [finalReport, ...prev]);
    return {
      deduplicated: false,
      reportId: finalReport.report_id,
      addedCount: finalReport.observations.length,
      skippedCount: 0,
      dedupKey: incomingKey,
    };
  };

  const handleUploadSubmit = async (e) => {
    e.preventDefault();
    if (!activeProfiles.length) {
      showToast('Create or restore an active profile before uploading reports.', 'error');
      return;
    }

    if (mode === 'LIVE') {
      if (!uploadFile) {
        showToast('Select a PDF, JPG, or PNG report file to upload.', 'error');
        return;
      }
      setUploadBusy(true);
      setUploadBanner(null);
      try {
        const formData = new FormData();
        formData.append('file', uploadFile);
        formData.append('source_type', uploadSourceType);
        if (uploadSourceName.trim()) {
          formData.append('lab_name_override', uploadSourceName.trim());
        }
        if (uploadReportDate) {
          formData.append('report_date_override', uploadReportDate);
        }

        const res = await fetch(`${API_BASE}/v1/reports/upload`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}` },
          body: formData,
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Upload failed on backend');

        if (data.status === 'AWAITING_PROFILE_CONFIRM') {
          const candidates = (data.suggested_profiles || []).map((sp) => ({
            profile_id: sp.profile_id,
            full_name: sp.display_name || sp.full_name || sp.profile_id,
            score: sp.similarity_score ?? data.best_similarity_score ?? 0,
          }));
          setHitlModal({
            isLive: true,
            threadId: data.thread_id,
            extractedName: data.extracted_name_on_report || 'Unknown',
            bestScore: data.best_similarity_score ?? 0,
            reason: data.reason || 'CONFIRM_PROFILE_MAPPING',
            candidates: candidates.length ? candidates : activeProfiles.map((p) => ({ ...p, score: 0 })),
            chosenProfileId: candidates[0]?.profile_id || activeProfiles[0].profile_id,
          });
        } else {
          const pid = data.profile_id || selectedProfile?.profile_id;
          const prof = profiles.find((p) => p.profile_id === pid);
          if (pid) {
            setSelectedProfileId(pid);
            await fetchLiveReportsForProfile(pid);
          }
          setUploadBanner({
            deduplicated: Boolean(data.deduplicated),
            reportId: data.report_id,
            profileName: prof?.full_name || pid,
            sourceName: data.source_name || uploadSourceName,
            reportDate: data.report_date || uploadReportDate,
            addedCount: data.inserted_observations ?? (data.observations?.length || 0),
            skippedCount: data.updated_observations ?? 0,
          });
        }
      } catch (err) {
        showToast(err.message, 'error');
      } finally {
        setUploadBusy(false);
      }
      return;
    }

    // Demo mode simulation
    setUploadBusy(true);
    setUploadBanner(null);

    const extractedObs = [
      { loinc_code: '4548-4', parameter: 'HbA1c', value: 7.1, unit: '%', ref_low: 4.0, ref_high: 5.6 },
      { loinc_code: '1558-6', parameter: 'Fasting Blood Glucose', value: 142, unit: 'mg/dL', ref_low: 70, ref_high: 99 },
      { loinc_code: '1742-6', parameter: 'ALT (SGPT)', value: 48, unit: 'U/L', ref_low: 7, ref_high: 45 },
    ];

    const draftReport = {
      report_id: `RPT-${Math.random().toString(16).slice(2, 8).toUpperCase()}`,
      source_type: uploadSourceType,
      source_name: uploadSourceName.trim() || 'Uploaded Lab',
      report_date: uploadReportDate,
      file_name: uploadFileName || `${uploadSourceName.replace(/\s+/g, '_')}_${uploadReportDate}.pdf`,
      observations: extractedObs,
    };

    const scored = activeProfiles
      .map((p) => ({
        ...p,
        score: computeTokenSimilarity(uploadPatientName, p.full_name),
      }))
      .sort((a, b) => b.score - a.score);

    const best = scored[0];
    setTimeout(() => {
      setUploadBusy(false);
      if (best && best.score === 100) {
        const res = ingestReportWithDedup(best.profile_id, draftReport);
        setSelectedProfileId(best.profile_id);
        setUploadBanner({
          ...res,
          profileName: best.full_name,
          sourceName: draftReport.source_name,
          reportDate: draftReport.report_date,
        });
      } else {
        setHitlModal({
          isLive: false,
          extractedName: uploadPatientName,
          bestScore: best ? best.score : 0,
          reason:
            best && best.score >= 75
              ? 'FUZZY_MATCH_CONFIRM (>=75%)'
              : 'LOW_MATCH_SELECT_PROFILE (<75%)',
          candidates: scored,
          chosenProfileId: best?.profile_id || activeProfiles[0].profile_id,
          draftReport,
        });
      }
    }, 350);
  };

  const confirmHitlMapping = async () => {
    if (!hitlModal) return;

    if (hitlModal.isLive) {
      try {
        const res = await fetch(`${API_BASE}/v1/reports/confirm-profile`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({
            thread_id: hitlModal.threadId,
            confirmed_profile_id: hitlModal.chosenProfileId,
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'Could not confirm profile mapping');

        const chosen = activeProfiles.find((p) => p.profile_id === hitlModal.chosenProfileId);
        setSelectedProfileId(hitlModal.chosenProfileId);
        await fetchLiveReportsForProfile(hitlModal.chosenProfileId);
        setUploadBanner({
          deduplicated: Boolean(data.deduplicated),
          reportId: data.report_id,
          profileName: chosen?.full_name || hitlModal.chosenProfileId,
          sourceName: data.source_name || uploadSourceName,
          reportDate: data.report_date || uploadReportDate,
          addedCount: data.inserted_observations ?? (data.observations?.length || 0),
          skippedCount: data.updated_observations ?? 0,
        });
        setHitlModal(null);
      } catch (err) {
        showToast(err.message, 'error');
      }
      return;
    }

    const chosen = activeProfiles.find((p) => p.profile_id === hitlModal.chosenProfileId);
    const res = ingestReportWithDedup(hitlModal.chosenProfileId, hitlModal.draftReport);
    setSelectedProfileId(hitlModal.chosenProfileId);
    setUploadBanner({
      ...res,
      profileName: chosen?.full_name || hitlModal.chosenProfileId,
      sourceName: hitlModal.draftReport.source_name,
      reportDate: hitlModal.draftReport.report_date,
    });
    setHitlModal(null);
  };

  // ============================================================================
  // ABDM / ABHA PULL (SANDBOX BASELINE + LIVE V3 CONSENT WORKFLOW)
  // ============================================================================
  const handleAbhaPull = async () => {
    const effectiveAbdmMode = mode === 'LIVE' ? 'LIVE_V3' : abdmMode;

    if (!selectedProfile || selectedProfile.deleted_at) {
      showToast('Select an active profile to pull ABHA records.', 'error');
      return;
    }
    if (effectiveAbdmMode === 'LIVE_V3' && !selectedProfile.abha_address) {
      showToast('Link an ABHA Address (e.g., name@abdm) using Edit Profile first.', 'error');
      return;
    }

    setAbdmBusy(true);
    setAbdmResult(null);

    if (mode === 'LIVE') {
      try {
        const res = await fetch(`${API_BASE}/v1/abdm/v3/consent/init`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
          },
          cache: 'no-store',
          body: JSON.stringify({
            profile_id: selectedProfile.profile_id,
            abha_address: selectedProfile.abha_address || null,
            lookback_days: 90,
          }),
        });
        const data = await res.json();
        if (!res.ok) throw new Error(data.detail || 'ABDM V3 consent request failed');
        setAbdmConsentState({
          requestId: data.consent_request_id,
          status: data.status || 'REQUESTED',
          abhaAddress: data.abha_address || selectedProfile.abha_address,
        });
        showToast(
          'ABDM V3 consent request sent. Approve it in your ABHA App, then click Refresh Status.',
          'success'
        );
        setAbdmBusy(false);
        return;
      } catch (err) {
        setAbdmBusy(false);
        showToast(err.message, 'error');
        return;
      }
    }

    const pullDate = new Date(Date.now() - 90 * 24 * 60 * 60 * 1000).toISOString().slice(0, 10);
    const fhirReport = {
      report_id: `RPT-ABDM-${Math.random().toString(16).slice(2, 7).toUpperCase()}`,
      source_type: 'ABDM_FHIR',
      source_name:
        effectiveAbdmMode === 'LIVE_V3'
          ? 'ABDM HIE-CM Live (Max Lab HIP)'
          : 'ABDM Sandbox FHIR Baseline',
      report_date: pullDate,
      file_name: `ABDM_FHIR_R4_${pullDate}.json`,
      observations: [
        { loinc_code: '4548-4', parameter: 'HbA1c', value: 6.6, unit: '%', ref_low: 4.0, ref_high: 5.6 },
        { loinc_code: '1558-6', parameter: 'Fasting Blood Glucose', value: 124, unit: 'mg/dL', ref_low: 70, ref_high: 99 },
        { loinc_code: '13457-7', parameter: 'LDL Cholesterol', value: 129, unit: 'mg/dL', ref_low: 0, ref_high: 100 },
        { loinc_code: '718-7', parameter: 'Hemoglobin', value: 14.3, unit: 'g/dL', ref_low: 13.0, ref_high: 17.0 },
      ],
    };

    if (effectiveAbdmMode === 'LIVE_V3') {
      const reqId = `ABDM-V3-${Math.random().toString(16).slice(2, 10).toUpperCase()}`;
      setAbdmConsentState({
        requestId: reqId,
        status: 'AWAITING_PHR_APPROVAL',
        abhaAddress: selectedProfile.abha_address,
      });
      setTimeout(() => {
        setAbdmConsentState({
          requestId: reqId,
          status: 'GRANTED_DECRYPTING_FIDELIUS',
          abhaAddress: selectedProfile.abha_address,
        });
        setTimeout(() => {
          const outcome = ingestReportWithDedup(selectedProfile.profile_id, fhirReport);
          setAbdmConsentState({
            requestId: reqId,
            status: 'COMPLETED',
            abhaAddress: selectedProfile.abha_address,
          });
          setAbdmResult({
            ...outcome,
            sourceName: fhirReport.source_name,
            reportDate: fhirReport.report_date,
            observations: fhirReport.observations,
          });
          setAbdmBusy(false);
        }, 700);
      }, 800);
    } else {
      setTimeout(() => {
        const outcome = ingestReportWithDedup(selectedProfile.profile_id, fhirReport);
        setAbdmResult({
          ...outcome,
          sourceName: fhirReport.source_name,
          reportDate: fhirReport.report_date,
          observations: fhirReport.observations,
        });
        setAbdmBusy(false);
      }, 450);
    }
  };

  const handleCheckAbdmConsentStatus = async () => {
    if (mode !== 'LIVE' || !abdmConsentState?.requestId) return;
    setAbdmCheckingConsent(true);
    try {
      const res = await fetch(
        `${API_BASE}/v1/abdm/v3/consent/${abdmConsentState.requestId}`,
        {
          headers: { Authorization: `Bearer ${token}` },
          cache: 'no-store',
        }
      );
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || 'Could not check ABDM consent status');
      setAbdmConsentState((prev) => ({
        ...prev,
        status: data.status || prev.status,
      }));
      if (data.status === 'COMPLETED' && selectedProfile?.profile_id) {
        await fetchLiveReportsForProfile(selectedProfile.profile_id);
        showToast('ABDM FHIR R4 report decrypted & synced into your vault!', 'success');
      } else {
        showToast(`Current ABDM consent status: ${data.status}`, 'info');
      }
    } catch (err) {
      showToast(err.message, 'error');
    } finally {
      setAbdmCheckingConsent(false);
    }
  };

  // ============================================================================
  // DOCTOR PDF EXPORT
  // ============================================================================
  const handleDoctorExport = async () => {
    if (!selectedProfile || selectedProfile.deleted_at) return;
    if (mode === 'LIVE') {
      try {
        const res = await fetch(
          `${API_BASE}/v1/profiles/${selectedProfile.profile_id}/export/doctor-pdf`,
          {
            headers: { Authorization: `Bearer ${token}` },
          }
        );
        if (!res.ok) throw new Error('Doctor PDF export failed on backend.');
        const blob = await res.blob();
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = `MedSaar_Doctor_Report_${selectedProfile.profile_id}.pdf`;
        a.click();
        URL.revokeObjectURL(url);
        return;
      } catch (err) {
        showToast(err.message, 'error');
        return;
      }
    }
    window.print();
  };

  // ============================================================================
  // RENDER: LOGIN SCREEN
  // ============================================================================
  if (!token) {
    return (
      <div className="min-h-screen bg-gradient-to-br from-slate-900 via-blue-950 to-slate-900 flex items-center justify-center p-4">
        <div className="w-full max-w-md bg-white rounded-2xl shadow-2xl overflow-hidden border border-slate-200">
          <div className="bg-blue-700 px-6 py-5 text-white">
            <div className="flex items-center justify-between">
              <div className="flex items-center gap-2.5">
                <HeartPulse className="w-7 h-7 text-emerald-300" />
                <div>
                  <h1 className="text-xl font-bold tracking-tight">MedSaar</h1>
                  <p className="text-xs text-blue-100">
                    Agentic Medical Report Vault &amp; Trend Analyzer
                  </p>
                </div>
              </div>
              <button
                onClick={() => {
                  const next = mode === 'DEMO' ? 'LIVE' : 'DEMO';
                  resetRecaptcha();
                  firebaseConfirmRef.current = null;
                  setMode(next);
                  setOtpSent(false);
                  setAuthError('');
                  setDevOtpHint('');
                  setOtpNotice('');
                  setResendCooldown(0);
                  setOtp(next === 'LIVE' ? '' : '123456');
                }}
                className="text-xs bg-blue-800 hover:bg-blue-900 px-2.5 py-1 rounded-full border border-blue-500 font-medium"
              >
                {mode === 'DEMO' ? 'Mode: Interactive Demo' : 'Mode: Live API'}
              </button>
            </div>
          </div>

          <div className="p-6 space-y-5">
            <div>
              <label className="block text-xs font-semibold uppercase tracking-wide text-slate-500 mb-1.5">
                Mobile Number (India +91)
              </label>
              <input
                type="tel"
                value={mobile}
                onChange={(e) => setMobile(e.target.value)}
                className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
                placeholder="+919876543210"
              />
            </div>

            {otpSent && (
              <div>
                <div className="flex items-center justify-between mb-1.5">
                  <label className="block text-xs font-semibold uppercase tracking-wide text-slate-500">
                    6-Digit OTP
                  </label>
                  {mode === 'LIVE' && (
                    <button
                      type="button"
                      onClick={handleSendOtp}
                      disabled={otpSending || resendCooldown > 0}
                      className="text-[11px] font-semibold text-blue-600 hover:underline disabled:opacity-50"
                    >
                      {resendCooldown > 0 ? `Resend in ${resendCooldown}s` : 'Resend SMS OTP'}
                    </button>
                  )}
                </div>
                <input
                  type="text"
                  inputMode="numeric"
                  autoComplete="one-time-code"
                  maxLength={6}
                  value={otp}
                  onChange={(e) => setOtp(e.target.value.replace(/\D/g, '').slice(0, 6))}
                  placeholder="Enter 6-digit OTP"
                  className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm tracking-widest font-mono focus:outline-none focus:ring-2 focus:ring-blue-500"
                />
                {otpNotice && (
                  <p className="text-[11px] text-emerald-700 font-medium mt-1.5">{otpNotice}</p>
                )}
                {devOtpHint && (
                  <p className="text-[11px] text-amber-700 font-medium mt-1.5">{devOtpHint}</p>
                )}
              </div>
            )}

            {authError && (
              <div className="text-xs text-red-700 bg-red-50 border border-red-200 rounded-lg p-3">
                {authError}
              </div>
            )}

            {!otpSent ? (
              <button
                onClick={handleSendOtp}
                disabled={otpSending}
                className="w-full bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white font-semibold py-2.5 rounded-xl text-sm transition"
              >
                {otpSending ? 'Sending SMS OTP via Firebase...' : 'Send Verification OTP'}
              </button>
            ) : (
              <div className="space-y-2.5">
                <button
                  onClick={() => handleVerifyOtp(false)}
                  disabled={verifyingOtp}
                  className="w-full bg-emerald-600 hover:bg-emerald-700 disabled:opacity-50 text-white font-semibold py-2.5 rounded-xl text-sm transition"
                >
                  {verifyingOtp ? 'Verifying OTP...' : 'Verify OTP & Open Clinical Vault'}
                </button>
                {mode === 'DEMO' && (
                  <button
                    onClick={() => handleVerifyOtp(true)}
                    className="w-full bg-slate-100 hover:bg-slate-200 text-slate-700 font-medium py-2 rounded-xl text-xs transition"
                  >
                    Test Fresh User Onboarding (0 Profiles)
                  </button>
                )}
              </div>
            )}

            {/* Invisible reCAPTCHA mount point for Firebase Phone Authentication */}
            <div id="medsaar-recaptcha-container" ref={recaptchaContainerRef} />

            <div className="pt-3 border-t border-slate-100 text-[11px] text-slate-500 flex items-start gap-2">
              <ShieldCheck className="w-4 h-4 text-emerald-600 shrink-0 mt-0.5" />
              <span>
                Firebase Phone Auth (SMS) • AES-256-GCM Zero-PII Vault • 30-Day Soft-Delete
                Recovery • Source + Date Deduplication • ABDM V3 Ready
              </span>
            </div>
          </div>
        </div>
      </div>
    );
  }

  // ============================================================================
  // RENDER: MAIN AUTHENTICATED CLINICAL WORKSPACE
  // ============================================================================
  const visibleReports = showDeletedReports
    ? profileReports
    : profileReports.filter((r) => !r.deleted_at);

  const deletedReportsCount = profileReports.filter((r) => Boolean(r.deleted_at)).length;

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900 pb-16">
      {/* ================================================================== */}
      {/* TOP NAVIGATION HEADER                                              */}
      {/* ================================================================== */}
      <header className="bg-slate-900 text-white border-b border-slate-800 sticky top-0 z-30">
        <div className="max-w-7xl mx-auto px-4 sm:px-6 h-16 flex items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <HeartPulse className="w-6 h-6 text-emerald-400 shrink-0" />
            <div>
              <div className="flex items-center gap-2">
                <span className="font-bold text-base tracking-tight">MedSaar Clinical Vault</span>
                <span className="text-[10px] font-semibold uppercase px-2 py-0.5 rounded-full bg-blue-800/80 text-blue-100 border border-blue-600/60">
                  {mode === 'LIVE' ? 'Live Cloud Run API' : 'Interactive Demo'}
                </span>
              </div>
              <p className="text-[11px] text-slate-400 hidden sm:block">
                Zero-PII Multi-Profile Report Analyzer • Source+Date Dedup • 30-Day Soft-Delete
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {selectedProfile && !selectedProfile.deleted_at && (
              <button
                onClick={handleDoctorExport}
                className="inline-flex items-center gap-1.5 text-xs font-semibold bg-emerald-600 hover:bg-emerald-700 text-white px-3 py-1.5 rounded-lg transition"
              >
                <Download className="w-3.5 h-3.5" />
                <span className="hidden sm:inline">Doctor PDF</span>
              </button>
            )}
            <button
              onClick={() => openCreateProfileModal(false)}
              className="inline-flex items-center gap-1.5 text-xs font-semibold bg-blue-600 hover:bg-blue-700 text-white px-3 py-1.5 rounded-lg transition"
            >
              <UserPlus className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">Add Profile</span>
            </button>
            <button
              onClick={() => {
                resetRecaptcha();
                firebaseConfirmRef.current = null;
                setToken(null);
                setOtpSent(false);
                setOtpNotice('');
                setAuthError('');
              }}
              className="inline-flex items-center gap-1.5 text-xs font-medium bg-slate-800 hover:bg-slate-700 text-slate-200 px-3 py-1.5 rounded-lg border border-slate-700 transition"
            >
              <LogOut className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">Sign Out</span>
            </button>
          </div>
        </div>
      </header>

      {/* ================================================================== */}
      {/* MANDATORY NON-DIAGNOSTIC CLINICAL DISCLAIMER BANNER                */}
      {/* ================================================================== */}
      <div className="bg-amber-50 border-b border-amber-200 text-amber-950 px-4 py-2 text-xs">
        <div className="max-w-7xl mx-auto flex items-center gap-2">
          <AlertTriangle className="w-4 h-4 text-amber-600 shrink-0" />
          <span className="font-medium">{MANDATORY_DISCLAIMER}</span>
        </div>
      </div>

      {/* ================================================================== */}
      {/* TOAST NOTIFICATION                                                 */}
      {/* ================================================================== */}
      {toast && (
        <div className="max-w-7xl mx-auto px-4 sm:px-6 pt-4">
          <div
            className={`rounded-xl px-4 py-3 text-xs font-medium flex items-center justify-between gap-3 border shadow-sm ${
              toast.tone === 'error'
                ? 'bg-red-50 border-red-200 text-red-800'
                : toast.tone === 'warning'
                ? 'bg-amber-50 border-amber-200 text-amber-900'
                : toast.tone === 'success'
                ? 'bg-emerald-50 border-emerald-200 text-emerald-900'
                : 'bg-blue-50 border-blue-200 text-blue-900'
            }`}
          >
            <span>{toast.message}</span>
            <button
              onClick={() => setToast(null)}
              className="p-1 rounded hover:bg-black/5"
              aria-label="Dismiss notice"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        </div>
      )}

      <main className="max-w-7xl mx-auto px-4 sm:px-6 pt-5 space-y-5">
        {/* ================================================================ */}
        {/* FAMILY PROFILES VAULT (ACTIVE + GREYED-OUT 30-DAY RECOVERY)      */}
        {/* ================================================================ */}
        <section className="bg-white rounded-2xl border border-slate-200 p-4 sm:p-5 shadow-sm space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-center gap-2">
              <Users className="w-5 h-5 text-blue-600" />
              <div>
                <h2 className="text-sm font-bold text-slate-900">
                  Family Profiles ({activeProfiles.length} Active
                  {deletedProfiles.length ? ` • ${deletedProfiles.length} Soft-Deleted` : ''})
                </h2>
                <p className="text-xs text-slate-500">
                  Select a profile to inspect deduplicated lab trends, or restore soft-deleted
                  profiles within 30 days.
                </p>
              </div>
            </div>
            <button
              onClick={() => openCreateProfileModal(false)}
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-blue-700 bg-blue-50 hover:bg-blue-100 border border-blue-200 px-3 py-1.5 rounded-lg transition"
            >
              <Plus className="w-3.5 h-3.5" /> New Profile
            </button>
          </div>

          {profiles.length === 0 ? (
            <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50 p-6 text-center space-y-2.5">
              <Users className="w-8 h-8 text-slate-400 mx-auto" />
              <p className="text-sm font-bold text-slate-800">No patient profiles created yet</p>
              <p className="text-xs text-slate-500 max-w-md mx-auto">
                You are browsing the workspace in preview mode. Create your first profile whenever
                you are ready to upload reports or link an ABHA address.
              </p>
              <button
                onClick={() => openCreateProfileModal(false)}
                className="inline-flex items-center gap-1.5 text-xs font-semibold bg-blue-600 hover:bg-blue-700 text-white px-4 py-2 rounded-xl transition"
              >
                <UserPlus className="w-4 h-4" /> Create Default Profile
              </button>
            </div>
          ) : (
            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
              {profiles.map((prof) => {
                const isSelected = selectedProfile?.profile_id === prof.profile_id;
                const isDeleted = Boolean(prof.deleted_at);
                const daysLeft = getDaysUntilPurge(prof.purge_after);

                return (
                  <div
                    key={prof.profile_id}
                    onClick={() => setSelectedProfileId(prof.profile_id)}
                    className={`rounded-xl border p-3.5 cursor-pointer transition space-y-2.5 ${
                      isDeleted
                        ? 'bg-slate-100/90 border-dashed border-slate-300 opacity-65 grayscale'
                        : isSelected
                        ? 'bg-blue-50/70 border-blue-500 ring-1 ring-blue-500/30'
                        : 'bg-white border-slate-200 hover:border-blue-300'
                    }`}
                  >
                    <div className="flex items-start justify-between gap-2">
                      <div>
                        <div className="flex items-center gap-1.5 flex-wrap">
                          <span
                            className={`text-sm font-bold ${
                              isDeleted ? 'line-through text-slate-500' : 'text-slate-900'
                            }`}
                          >
                            {prof.full_name}
                          </span>
                          {prof.is_default && !isDeleted && (
                            <span className="text-[10px] font-semibold bg-blue-100 text-blue-700 px-1.5 py-0.5 rounded">
                              Default
                            </span>
                          )}
                          {isDeleted && (
                            <span className="text-[10px] font-semibold bg-slate-200 text-slate-700 px-1.5 py-0.5 rounded">
                              Soft-Deleted
                            </span>
                          )}
                        </div>
                        <p className="text-[11px] text-slate-500 mt-0.5">
                          <span className="font-mono">{prof.profile_id}</span> • {prof.age} yrs •{' '}
                          <span className="capitalize">{prof.gender}</span>
                        </p>
                        <p className="text-[11px] text-slate-500 truncate">
                          ABHA:{' '}
                          <span className="font-mono text-slate-700">
                            {prof.abha_address || 'Not linked'}
                          </span>
                        </p>
                      </div>
                    </div>

                    <div
                      className="flex items-center justify-between gap-2 pt-2 border-t border-slate-200/70"
                      onClick={(e) => e.stopPropagation()}
                    >
                      {!isDeleted ? (
                        <>
                          <button
                            onClick={() => openEditProfileModal(prof)}
                            className="inline-flex items-center gap-1 text-[11px] font-semibold text-blue-700 hover:bg-blue-100/70 px-2 py-1 rounded-md transition"
                          >
                            <Edit3 className="w-3 h-3" /> Edit Profile
                          </button>
                          <button
                            onClick={() => setConfirmModal({ type: 'PROFILE', target: prof })}
                            className="inline-flex items-center gap-1 text-[11px] font-semibold text-red-700 hover:bg-red-50 px-2 py-1 rounded-md transition"
                          >
                            <Trash2 className="w-3 h-3" /> Delete Profile
                          </button>
                        </>
                      ) : (
                        <>
                          <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-slate-600">
                            <Clock className="w-3 h-3" /> Purge in {daysLeft}d
                          </span>
                          <button
                            onClick={() => handleRestoreProfile(prof.profile_id)}
                            className="inline-flex items-center gap-1 text-[11px] font-semibold bg-emerald-600 hover:bg-emerald-700 text-white px-2.5 py-1 rounded-md transition"
                          >
                            <RotateCcw className="w-3 h-3" /> Restore
                          </button>
                        </>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </section>

        {/* ================================================================ */}
        {/* EXPLORE OVERVIEW CARDS (WHEN USER HAS 0 PROFILES)                */}
        {/* ================================================================ */}
        {!selectedProfile && (
          <section className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-2">
              <div className="w-9 h-9 rounded-xl bg-blue-50 text-blue-600 flex items-center justify-center">
                <Activity className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-bold text-slate-900">Longitudinal Lab Trends</h3>
              <p className="text-xs text-slate-500">
                Track biomarkers over time against allowable reference ranges with automatic
                alerts for persistent out-of-range parameters.
              </p>
            </div>
            <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-2">
              <div className="w-9 h-9 rounded-xl bg-emerald-50 text-emerald-600 flex items-center justify-center">
                <FileText className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-bold text-slate-900">Deduplicated Reports Vault</h3>
              <p className="text-xs text-slate-500">
                Upload scans or PDFs from any lab. Duplicates are automatically merged by source
                and date, with a 30-day soft-delete recovery window.
              </p>
            </div>
            <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-2">
              <div className="w-9 h-9 rounded-xl bg-indigo-50 text-indigo-600 flex items-center justify-center">
                <Cloud className="w-5 h-5" />
              </div>
              <h3 className="text-sm font-bold text-slate-900">ABDM / ABHA FHIR R4 Pull</h3>
              <p className="text-xs text-slate-500">
                Link an ABHA Address to fetch encrypted diagnostic reports directly from
                ABDM-participating labs and hospitals.
              </p>
            </div>
          </section>
        )}

        {/* ================================================================ */}
        {/* MAIN WORKSPACE TABS (WHEN A PROFILE IS SELECTED)                 */}
        {/* ================================================================ */}
        {selectedProfile && (
          <>
            {selectedProfile.deleted_at && (
              <div className="bg-slate-200/80 border border-dashed border-slate-400 rounded-2xl p-4 flex flex-wrap items-center justify-between gap-3">
                <div className="flex items-start gap-2.5 text-xs text-slate-700">
                  <Clock className="w-4 h-4 text-slate-600 shrink-0 mt-0.5" />
                  <div>
                    <p className="font-bold text-slate-900">
                      This profile is soft-deleted (Permanent erasure in{' '}
                      {getDaysUntilPurge(selectedProfile.purge_after)} days)
                    </p>
                    <p>
                      Soft-deleted profiles and their linked reports are excluded from active
                      longitudinal trends. Restore within 30 days to resume tracking.
                    </p>
                  </div>
                </div>
                <button
                  onClick={() => handleRestoreProfile(selectedProfile.profile_id)}
                  className="inline-flex items-center gap-1.5 text-xs font-semibold bg-emerald-600 hover:bg-emerald-700 text-white px-3.5 py-2 rounded-xl transition"
                >
                  <RotateCcw className="w-3.5 h-3.5" /> Restore Profile Now
                </button>
              </div>
            )}

            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="inline-flex flex-wrap bg-white p-1 rounded-xl border border-slate-200 shadow-sm gap-1">
                {[
                  {
                    id: 'ANALYTICS',
                    label: `Longitudinal Trends (${analytics.parameters.length})`,
                    icon: Activity,
                  },
                  {
                    id: 'REPORTS',
                    label: `Reports Vault (${profileReports.filter((r) => !r.deleted_at).length}${
                      deletedReportsCount ? ` + ${deletedReportsCount} Deleted` : ''
                    })`,
                    icon: FileText,
                  },
                  { id: 'UPLOAD_ABDM', label: 'Upload / Live ABHA Pull', icon: FileUp },
                ].map((tab) => {
                  const Icon = tab.icon;
                  const active = activeTab === tab.id;
                  return (
                    <button
                      key={tab.id}
                      onClick={() => setActiveTab(tab.id)}
                      className={`inline-flex items-center gap-1.5 px-3.5 py-2 rounded-lg text-xs font-semibold transition ${
                        active
                          ? 'bg-blue-600 text-white shadow-sm'
                          : 'text-slate-600 hover:bg-slate-100'
                      }`}
                    >
                      <Icon className="w-3.5 h-3.5" />
                      {tab.label}
                    </button>
                  );
                })}
              </div>

              {(dedupSummary.duplicateReportsCollapsed > 0 ||
                dedupSummary.duplicateObservationsSkipped > 0) && (
                <div className="inline-flex items-center gap-1.5 text-[11px] font-semibold bg-emerald-50 text-emerald-800 border border-emerald-200 px-3 py-1.5 rounded-full">
                  <Sparkles className="w-3.5 h-3.5 text-emerald-600" />
                  Deduplicated {dedupSummary.duplicateReportsCollapsed} report(s) &amp;{' '}
                  {dedupSummary.duplicateObservationsSkipped} duplicate reading(s) by Source + Date
                </div>
              )}
            </div>

            {/* ============================================================ */}
            {/* TAB 1: LONGITUDINAL TRENDS & PERSISTENT ALERTS               */}
            {/* ============================================================ */}
            {activeTab === 'ANALYTICS' && (
              <div className="space-y-5">
                {analytics.persistentAlerts.length > 0 && (
                  <div className="bg-red-50 border border-red-200 rounded-2xl p-4 space-y-3">
                    <div className="flex items-center gap-2 text-red-900">
                      <ShieldAlert className="w-5 h-5 text-red-600 shrink-0" />
                      <h3 className="text-sm font-bold">
                        Persistent Out-of-Range Parameters (≥ 2 Consecutive Reports)
                      </h3>
                    </div>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                      {analytics.persistentAlerts.map((alert) => (
                        <div
                          key={alert.parameter}
                          className="bg-white rounded-xl p-3 border border-red-200/80 text-xs space-y-1"
                        >
                          <div className="flex items-center justify-between">
                            <span className="font-bold text-slate-900">{alert.parameter}</span>
                            <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-red-100 text-red-700">
                              {alert.flag} × {alert.consecutive_count}
                            </span>
                          </div>
                          <p className="text-slate-600">{alert.note}</p>
                          <p className="text-[11px] font-semibold text-blue-700">
                            Suggested Consultation: {alert.suggested_specialist}
                          </p>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {loadingReports ? (
                  <div className="bg-white rounded-2xl border border-slate-200 p-10 text-center text-xs text-slate-500">
                    Loading encrypted clinical trends...
                  </div>
                ) : analytics.parameters.length === 0 ? (
                  <div className="bg-white rounded-2xl border border-slate-200 p-10 text-center">
                    <Activity className="w-8 h-8 text-slate-300 mx-auto mb-2" />
                    <p className="text-sm font-semibold text-slate-700">
                      No active lab readings available
                    </p>
                    <p className="text-xs text-slate-500 mt-1">
                      Upload a report, pull via ABHA, or restore a soft-deleted report from the
                      Reports Vault.
                    </p>
                  </div>
                ) : (
                  <div className="grid grid-cols-1 lg:grid-cols-3 gap-5">
                    <div className="bg-white rounded-2xl border border-slate-200 p-4 space-y-2 shadow-sm">
                      <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500 mb-2">
                        Tracked Biomarkers ({analytics.parameters.length})
                      </h3>
                      {analytics.parameters.map((p) => {
                        const abnormal = p.latest_flag !== 'NORMAL';
                        const active = activeParam?.parameter === p.parameter;
                        return (
                          <button
                            key={p.parameter}
                            onClick={() => setSelectedParamName(p.parameter)}
                            className={`w-full text-left p-3 rounded-xl border transition flex items-center justify-between ${
                              active
                                ? 'bg-blue-50 border-blue-500'
                                : 'bg-white border-slate-200 hover:border-blue-200'
                            }`}
                          >
                            <div>
                              <div className="text-xs font-bold text-slate-900">{p.parameter}</div>
                              <div className="text-[11px] text-slate-500">
                                {p.history.length} reading{p.history.length > 1 ? 's' : ''} •{' '}
                                {p.trend_direction}
                              </div>
                            </div>
                            <div className="text-right">
                              <div
                                className={`text-sm font-bold ${
                                  abnormal ? 'text-red-600' : 'text-emerald-700'
                                }`}
                              >
                                {p.latest_value}{' '}
                                <span className="text-[10px] font-normal">{p.unit}</span>
                              </div>
                              <span
                                className={`text-[10px] font-semibold px-1.5 py-0.5 rounded ${
                                  abnormal
                                    ? 'bg-red-100 text-red-700'
                                    : 'bg-emerald-100 text-emerald-700'
                                }`}
                              >
                                {p.latest_flag}
                              </span>
                            </div>
                          </button>
                        );
                      })}
                    </div>

                    <div className="lg:col-span-2 bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4">
                      {activeParam && (
                        <>
                          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-100 pb-3">
                            <div>
                              <h3 className="text-base font-bold text-slate-900">
                                {activeParam.parameter}{' '}
                                <span className="text-xs font-mono font-normal text-slate-400">
                                  (LOINC {activeParam.loinc_code})
                                </span>
                              </h3>
                              <p className="text-xs text-slate-500">
                                Reference Range: {activeParam.ref_low ?? '—'} –{' '}
                                {activeParam.ref_high ?? '—'} {activeParam.unit} • Deduplicated by
                                Source &amp; Date
                              </p>
                            </div>
                            <span
                              className={`inline-flex items-center gap-1 text-xs font-bold px-3 py-1 rounded-full ${
                                activeParam.latest_flag !== 'NORMAL'
                                  ? 'bg-red-100 text-red-700'
                                  : 'bg-emerald-100 text-emerald-700'
                              }`}
                            >
                              {activeParam.trend_direction.startsWith('Rising') ? (
                                <TrendingUp className="w-3.5 h-3.5" />
                              ) : (
                                <TrendingDown className="w-3.5 h-3.5" />
                              )}
                              {activeParam.trend_direction}
                            </span>
                          </div>

                          <TrendLineChart param={activeParam} />

                          <div className="overflow-x-auto">
                            <table className="w-full text-xs">
                              <thead>
                                <tr className="text-left text-slate-500 border-b border-slate-200">
                                  <th className="py-2 pr-3">Report Date</th>
                                  <th className="py-2 pr-3">Source / Lab</th>
                                  <th className="py-2 pr-3">Value</th>
                                  <th className="py-2">Status</th>
                                </tr>
                              </thead>
                              <tbody className="divide-y divide-slate-100">
                                {activeParam.history.map((row, idx) => (
                                  <tr key={`${row.report_id}-${idx}`}>
                                    <td className="py-2 pr-3 font-medium">
                                      {formatShortDate(row.report_date)}
                                    </td>
                                    <td className="py-2 pr-3 text-slate-600">{row.source_name}</td>
                                    <td className="py-2 pr-3 font-bold">
                                      {row.value} {row.unit}
                                    </td>
                                    <td className="py-2">
                                      <span
                                        className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                          row.flag !== 'NORMAL'
                                            ? 'bg-red-100 text-red-700'
                                            : 'bg-emerald-100 text-emerald-700'
                                        }`}
                                      >
                                        {row.flag}
                                      </span>
                                    </td>
                                  </tr>
                                ))}
                              </tbody>
                            </table>
                          </div>
                        </>
                      )}
                    </div>
                  </div>
                )}
              </div>
            )}

            {/* ============================================================ */}
            {/* TAB 2: REPORTS VAULT (SOFT DELETE + GREYED-OUT 30-DAY RESTORE) */}
            {/* ============================================================ */}
            {activeTab === 'REPORTS' && (
              <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4">
                <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
                  <div>
                    <h3 className="text-sm font-bold text-slate-900">
                      Ingested Reports for {selectedProfile.full_name}
                    </h3>
                    <p className="text-xs text-slate-500">
                      Reports are deduplicated automatically by{' '}
                      <strong>Source + Report Date</strong>. Soft-deleted reports remain greyed out
                      for 30 days with one-click recovery.
                    </p>
                  </div>
                  <label className="inline-flex items-center gap-2 text-xs font-medium text-slate-700 cursor-pointer">
                    <input
                      type="checkbox"
                      checked={showDeletedReports}
                      onChange={(e) => setShowDeletedReports(e.target.checked)}
                      className="rounded border-slate-300"
                    />
                    Show Deleted Reports ({deletedReportsCount})
                  </label>
                </div>

                {visibleReports.length === 0 ? (
                  <p className="text-xs text-slate-500 py-8 text-center">No reports to display.</p>
                ) : (
                  <div className="space-y-3">
                    {visibleReports.map((rep) => {
                      const isDeleted = Boolean(rep.deleted_at);
                      const daysLeft = getDaysUntilPurge(rep.purge_after);

                      return (
                        <div
                          key={rep.report_id}
                          className={`rounded-xl border p-4 transition ${
                            isDeleted
                              ? 'bg-slate-100/90 border-dashed border-slate-300 opacity-65 grayscale'
                              : 'bg-white border-slate-200 hover:border-blue-300'
                          }`}
                        >
                          <div className="flex flex-wrap items-start justify-between gap-3">
                            <div className="space-y-1">
                              <div className="flex items-center gap-2 flex-wrap">
                                <span
                                  className={`text-sm font-bold ${
                                    isDeleted ? 'line-through text-slate-500' : 'text-slate-900'
                                  }`}
                                >
                                  {rep.source_name}
                                </span>
                                <span className="text-[10px] font-mono bg-slate-100 border border-slate-200 text-slate-600 px-2 py-0.5 rounded">
                                  {rep.report_id}
                                </span>
                                <span className="text-[10px] font-semibold bg-blue-50 text-blue-700 px-2 py-0.5 rounded">
                                  {rep.source_type}
                                </span>
                                {rep.deduplicated_merges > 0 && !isDeleted && (
                                  <span className="text-[10px] font-semibold bg-emerald-50 text-emerald-700 border border-emerald-200 px-2 py-0.5 rounded">
                                    Deduplicated ({rep.deduplicated_merges} merge)
                                  </span>
                                )}
                              </div>
                              <p className="text-xs text-slate-500">
                                Report Date: <strong>{formatShortDate(rep.report_date)}</strong> •
                                File: {rep.file_name || '—'} • {(rep.observations || []).length}{' '}
                                biomarkers
                              </p>
                              <div className="flex flex-wrap gap-1.5 pt-1">
                                {(rep.observations || []).map((obs, i) => (
                                  <span
                                    key={i}
                                    className="text-[11px] bg-slate-50 border border-slate-200 rounded-md px-2 py-0.5 text-slate-700"
                                  >
                                    {obs.parameter}: <strong>{obs.value}</strong> {obs.unit}
                                  </span>
                                ))}
                              </div>
                            </div>

                            <div className="flex items-center gap-2">
                              {!isDeleted ? (
                                <button
                                  onClick={() => setConfirmModal({ type: 'REPORT', target: rep })}
                                  className="inline-flex items-center gap-1.5 text-xs font-semibold text-red-700 bg-red-50 hover:bg-red-100 border border-red-200 px-3 py-1.5 rounded-lg"
                                >
                                  <Trash2 className="w-3.5 h-3.5" /> Delete Report
                                </button>
                              ) : (
                                <div className="flex flex-col items-end gap-1.5">
                                  <span className="inline-flex items-center gap-1 text-[11px] font-semibold text-slate-600">
                                    <Clock className="w-3.5 h-3.5" /> Permanent delete in {daysLeft}{' '}
                                    days
                                  </span>
                                  <button
                                    onClick={() => handleRestoreReport(rep)}
                                    disabled={Boolean(selectedProfile.deleted_at)}
                                    className="inline-flex items-center gap-1.5 text-xs font-semibold bg-emerald-600 hover:bg-emerald-700 disabled:opacity-40 text-white px-3 py-1.5 rounded-lg"
                                  >
                                    <RotateCcw className="w-3.5 h-3.5" /> Restore Report
                                  </button>
                                </div>
                              )}
                            </div>
                          </div>
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            {/* ============================================================ */}
            {/* TAB 3: UPLOAD (WITH SOURCE+DATE DEDUP) & LIVE ABHA V3 PULL   */}
            {/* ============================================================ */}
            {activeTab === 'UPLOAD_ABDM' && (
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
                <form
                  onSubmit={handleUploadSubmit}
                  className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4"
                >
                  <div className="flex items-center gap-2 border-b border-slate-100 pb-3">
                    <FileUp className="w-5 h-5 text-blue-600" />
                    <div>
                      <h3 className="text-sm font-bold text-slate-900">
                        1. Upload Scan / PDF / Partner Report
                      </h3>
                      <p className="text-xs text-slate-500">
                        Automatically deduplicates by <strong>Source + Report Date</strong> &amp;
                        checks 75% fuzzy name match.
                      </p>
                    </div>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="block text-xs font-semibold text-slate-600 mb-1">
                        Source Channel
                      </label>
                      <select
                        value={uploadSourceType}
                        onChange={(e) => setUploadSourceType(e.target.value)}
                        className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                      >
                        {SOURCE_OPTIONS.map((opt) => (
                          <option key={opt.value} value={opt.value}>
                            {opt.label}
                          </option>
                        ))}
                      </select>
                    </div>
                    <div>
                      <label className="block text-xs font-semibold text-slate-600 mb-1">
                        Lab / Source Name
                      </label>
                      <input
                        type="text"
                        value={uploadSourceName}
                        onChange={(e) => setUploadSourceName(e.target.value)}
                        className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                        placeholder="e.g., Dr. Lal PathLabs"
                      />
                    </div>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                    <div>
                      <label className="block text-xs font-semibold text-slate-600 mb-1">
                        Report Date
                      </label>
                      <input
                        type="date"
                        value={uploadReportDate}
                        onChange={(e) => setUploadReportDate(e.target.value)}
                        className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                      />
                    </div>
                    {mode === 'DEMO' && (
                      <div>
                        <label className="block text-xs font-semibold text-slate-600 mb-1">
                          Name Printed on Report (Test 75% Gate)
                        </label>
                        <input
                          type="text"
                          value={uploadPatientName}
                          onChange={(e) => setUploadPatientName(e.target.value)}
                          className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
                        />
                      </div>
                    )}
                  </div>

                  <div className="border-2 border-dashed border-slate-300 rounded-xl p-4 text-center bg-slate-50">
                    <input
                      type="file"
                      accept=".pdf,.jpg,.jpeg,.png"
                      onChange={(e) => {
                        const f = e.target.files?.[0] || null;
                        setUploadFile(f);
                        setUploadFileName(f?.name || '');
                      }}
                      className="text-xs text-slate-600"
                    />
                    <p className="text-[11px] text-slate-500 mt-1.5">
                      {mode === 'LIVE'
                        ? 'Uploads directly to Cloud Run Gemini Vision OCR & deduplicates in PostgreSQL 18 by Source + Date.'
                        : 'Tip: Keep Dr. Lal PathLabs + 2026-12-10 to see live Source+Date deduplication merge without duplicating chart points!'}
                    </p>
                  </div>

                  <button
                    type="submit"
                    disabled={uploadBusy || Boolean(selectedProfile.deleted_at)}
                    className="w-full bg-blue-600 hover:bg-blue-700 disabled:opacity-40 text-white font-semibold py-2.5 rounded-xl text-xs transition"
                  >
                    {uploadBusy
                      ? 'Running OCR & Deduplication...'
                      : 'Extract, Deduplicate & Save Report'}
                  </button>

                  {uploadBanner && (
                    <div
                      className={`rounded-xl p-3.5 text-xs border ${
                        uploadBanner.deduplicated
                          ? 'bg-amber-50 border-amber-200 text-amber-950'
                          : 'bg-emerald-50 border-emerald-200 text-emerald-950'
                      }`}
                    >
                      <div className="font-bold flex items-center gap-1.5">
                        <CheckCircle2 className="w-4 h-4 shrink-0" />
                        {uploadBanner.deduplicated
                          ? `Deduplicated by Source & Date (${uploadBanner.sourceName} • ${formatShortDate(
                              uploadBanner.reportDate
                            )})`
                          : `Saved New Report ${uploadBanner.reportId}`}
                      </div>
                      <p className="mt-1">
                        Mapped to <strong>{uploadBanner.profileName}</strong> •{' '}
                        {uploadBanner.addedCount} new parameter(s) added,{' '}
                        {uploadBanner.skippedCount} duplicate reading(s) deduplicated.
                      </p>
                    </div>
                  )}
                </form>

                {/* Card 2: ABDM / ABHA V3 FHIR R4 Pull */}
                <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4">
                  <div className="flex items-center justify-between border-b border-slate-100 pb-3">
                    <div className="flex items-center gap-2">
                      <Cloud className="w-5 h-5 text-emerald-600" />
                      <div>
                        <h3 className="text-sm font-bold text-slate-900">
                          2. ABDM / ABHA FHIR R4 Report Pull
                        </h3>
                        <p className="text-xs text-slate-500">
                          Pull standardized HL7 FHIR R4 DiagnosticReports with Fidelius ECDH
                          decryption.
                        </p>
                      </div>
                    </div>
                  </div>

                  <div className="bg-slate-50 rounded-xl p-3 border border-slate-200 flex items-center justify-between text-xs">
                    <div>
                      <span className="text-slate-500">Linked ABHA Address: </span>
                      <strong className="font-mono text-slate-900">
                        {selectedProfile.abha_address || 'Not Linked'}
                      </strong>
                    </div>
                    <button
                      onClick={() => openEditProfileModal(selectedProfile)}
                      disabled={Boolean(selectedProfile.deleted_at)}
                      className="text-blue-600 hover:underline font-semibold disabled:opacity-40"
                    >
                      Edit ABHA
                    </button>
                  </div>

                  {mode === 'LIVE' ? (
                    <div className="bg-blue-50 border border-blue-200 rounded-xl p-3 text-xs text-blue-950 flex items-start gap-2">
                      <ShieldCheck className="w-4 h-4 text-blue-600 shrink-0 mt-0.5" />
                      <div>
                        <div className="font-semibold">Live ABDM V3 HIU Mode</div>
                        <div className="text-[11px] text-blue-800">
                          Sends an HIE-CM DiagnosticReport consent request to the linked ABHA
                          address and decrypts pushed FHIR R4 bundles via Fidelius ECDH.
                        </div>
                      </div>
                    </div>
                  ) : (
                    <div className="grid grid-cols-2 gap-2">
                      <button
                        onClick={() => setAbdmMode('SANDBOX')}
                        className={`p-2.5 rounded-xl border text-left text-xs ${
                          abdmMode === 'SANDBOX'
                            ? 'bg-emerald-50 border-emerald-500 text-emerald-950 font-semibold'
                            : 'bg-white border-slate-200 text-slate-600'
                        }`}
                      >
                        <div>Sandbox Baseline</div>
                        <div className="text-[10px] font-normal text-slate-500">
                          Instant 90-day FHIR test pull
                        </div>
                      </button>
                      <button
                        onClick={() => setAbdmMode('LIVE_V3')}
                        className={`p-2.5 rounded-xl border text-left text-xs ${
                          abdmMode === 'LIVE_V3'
                            ? 'bg-blue-50 border-blue-500 text-blue-950 font-semibold'
                            : 'bg-white border-slate-200 text-slate-600'
                        }`}
                      >
                        <div>Live ABDM V3 HIU</div>
                        <div className="text-[10px] font-normal text-slate-500">
                          HIE-CM Consent + Fidelius ECDH
                        </div>
                      </button>
                    </div>
                  )}

                  <button
                    onClick={handleAbhaPull}
                    disabled={abdmBusy || Boolean(selectedProfile.deleted_at)}
                    className="w-full bg-emerald-600 hover:bg-emerald-700 disabled:opacity-40 text-white font-semibold py-2.5 rounded-xl text-xs transition inline-flex items-center justify-center gap-2"
                  >
                    <RefreshCw className={`w-4 h-4 ${abdmBusy ? 'animate-spin' : ''}`} />
                    {abdmBusy
                      ? 'Processing ABDM Request...'
                      : mode === 'LIVE' || abdmMode === 'LIVE_V3'
                      ? 'Initiate Live ABDM V3 Consent & Pull'
                      : 'Pull 90-Day ABHA Baseline Report'}
                  </button>

                  {abdmConsentState && (
                    <div className="bg-blue-50 border border-blue-200 rounded-xl p-3 text-xs space-y-2">
                      <div className="space-y-1">
                        <div className="font-bold text-blue-900">
                          ABDM V3 Consent Request:{' '}
                          <span className="font-mono">{abdmConsentState.requestId}</span>
                        </div>
                        <div className="text-blue-800">
                          Status: <strong>{abdmConsentState.status}</strong> (
                          {abdmConsentState.abhaAddress})
                        </div>
                      </div>
                      {mode === 'LIVE' && abdmConsentState.status !== 'COMPLETED' && (
                        <button
                          type="button"
                          onClick={handleCheckAbdmConsentStatus}
                          disabled={abdmCheckingConsent}
                          className="inline-flex items-center gap-1.5 text-[11px] font-semibold bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white px-3 py-1.5 rounded-lg transition"
                        >
                          <RefreshCw
                            className={`w-3 h-3 ${abdmCheckingConsent ? 'animate-spin' : ''}`}
                          />
                          {abdmCheckingConsent ? 'Checking...' : 'Refresh Consent Status'}
                        </button>
                      )}
                    </div>
                  )}

                  {abdmResult && (
                    <div className="bg-emerald-50 border border-emerald-200 rounded-xl p-3.5 text-xs space-y-2">
                      <div className="font-bold text-emerald-900 flex items-center gap-1.5">
                        <CheckCircle2 className="w-4 h-4" />
                        {abdmResult.deduplicated
                          ? `ABHA Report Deduplicated (${abdmResult.sourceName} • ${formatShortDate(
                              abdmResult.reportDate
                            )})`
                          : `ABDM FHIR R4 Pull Saved (${abdmResult.reportId})`}
                      </div>
                      <div className="flex flex-wrap gap-1.5">
                        {(abdmResult.observations || []).map((o, idx) => (
                          <span
                            key={idx}
                            className="bg-white border border-emerald-200 rounded-md px-2 py-0.5 text-[11px] text-emerald-900"
                          >
                            {o.parameter}: <strong>{o.value}</strong> {o.unit}
                          </span>
                        ))}
                      </div>
                      <button
                        onClick={() => setActiveTab('ANALYTICS')}
                        className="inline-flex items-center gap-1 text-emerald-800 font-bold hover:underline pt-1"
                      >
                        View Pulled Biomarkers in Longitudinal Trends{' '}
                        <ArrowRight className="w-3.5 h-3.5" />
                      </button>
                    </div>
                  )}
                </div>
              </div>
            )}
          </>
        )}
      </main>

      {/* ================================================================== */}
      {/* MODAL 1: SOFT-DELETE CONFIRMATION (PROFILE OR REPORT)              */}
      {/* ================================================================== */}
      {confirmModal && (
        <div className="fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full shadow-2xl border border-slate-200 overflow-hidden">
            <div className="bg-red-50 px-5 py-4 border-b border-red-100 flex items-center gap-3">
              <div className="w-10 h-10 rounded-full bg-red-100 text-red-700 flex items-center justify-center shrink-0">
                <Trash2 className="w-5 h-5" />
              </div>
              <div>
                <h3 className="text-sm font-bold text-red-950">
                  Confirm {confirmModal.type === 'PROFILE' ? 'Profile' : 'Report'} Deletion
                </h3>
                <p className="text-xs text-red-700">30-Day Soft Delete &amp; Auto-Purge Policy</p>
              </div>
            </div>

            <div className="p-5 space-y-3 text-xs text-slate-700">
              {confirmModal.type === 'PROFILE' ? (
                <p>
                  Are you sure you want to delete profile{' '}
                  <strong>
                    {confirmModal.target.full_name} ({confirmModal.target.profile_id})
                  </strong>
                  ?
                </p>
              ) : (
                <p>
                  Are you sure you want to delete report{' '}
                  <strong>
                    {confirmModal.target.source_name} (
                    {formatShortDate(confirmModal.target.report_date)})
                  </strong>
                  ?
                </p>
              )}

              <div className="bg-slate-50 border border-slate-200 rounded-xl p-3 space-y-1.5 text-[11px] text-slate-600">
                <p className="flex items-start gap-1.5">
                  <Clock className="w-3.5 h-3.5 text-amber-600 shrink-0 mt-0.5" />
                  <span>
                    <strong>Soft Delete (30 Days):</strong> The{' '}
                    {confirmModal.type === 'PROFILE' ? 'profile and its reports' : 'report'} will
                    appear <strong>greyed out</strong> and can be restored anytime within{' '}
                    <strong>30 days</strong>.
                  </span>
                </p>
                <p className="flex items-start gap-1.5">
                  <AlertTriangle className="w-3.5 h-3.5 text-red-600 shrink-0 mt-0.5" />
                  <span>
                    <strong>Permanent Erasure:</strong> After 30 days (
                    {formatShortDate(addDaysIso(new Date(), SOFT_DELETE_DAYS))}), encrypted records
                    and raw GCS files will be permanently deleted in compliance with DPDP Rules.
                  </span>
                </p>
              </div>

              <div className="flex items-center justify-end gap-2 pt-2">
                <button
                  onClick={() => setConfirmModal(null)}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-slate-700 font-semibold hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  onClick={executeConfirmedDelete}
                  className="px-4 py-2 rounded-xl bg-red-600 hover:bg-red-700 text-white font-semibold"
                >
                  Yes, Soft Delete
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ================================================================== */}
      {/* MODAL 2: CREATE / EDIT PROFILE                                     */}
      {/* ================================================================== */}
      {profileModal && (
        <div
          onClick={() => setProfileModal(null)}
          className="fixed inset-0 z-50 bg-slate-900/60 flex items-center justify-center p-4"
        >
          <form
            onSubmit={handleSaveProfile}
            onClick={(e) => e.stopPropagation()}
            className="bg-white rounded-2xl max-w-md w-full shadow-2xl border border-slate-200 overflow-hidden"
          >
            <div className="px-5 py-4 border-b border-slate-100 flex items-center justify-between">
              <h3 className="text-sm font-bold text-slate-900">
                {profileModal.mode === 'CREATE'
                  ? 'Create Patient Profile'
                  : 'Modify Profile Details'}
              </h3>
              <button
                type="button"
                onClick={() => setProfileModal(null)}
                aria-label="Close modal"
                title="Close and explore page"
                className="p-1.5 rounded-lg text-slate-500 hover:text-slate-800 hover:bg-slate-100 transition"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 space-y-3.5 text-xs">
              {profileModal.isMandatory && (
                <p className="text-[11px] text-slate-500 bg-slate-50 border border-slate-200 rounded-lg p-2.5">
                  Create your first profile to start tracking lab reports, or click{' '}
                  <strong>Skip for Now</strong> / <strong>×</strong> to look around first.
                </p>
              )}

              <div>
                <label className="block font-semibold text-slate-600 mb-1">Full Name</label>
                <input
                  type="text"
                  required
                  value={profileModal.data.full_name}
                  onChange={(e) =>
                    setProfileModal((m) => ({
                      ...m,
                      data: { ...m.data, full_name: e.target.value },
                    }))
                  }
                  placeholder="e.g., Rajesh Kumar Sharma"
                  className="w-full rounded-lg border border-slate-300 px-3 py-2"
                />
              </div>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block font-semibold text-slate-600 mb-1">Age (Years)</label>
                  <input
                    type="number"
                    min={0}
                    max={120}
                    required
                    value={profileModal.data.age}
                    onChange={(e) =>
                      setProfileModal((m) => ({
                        ...m,
                        data: { ...m.data, age: e.target.value },
                      }))
                    }
                    className="w-full rounded-lg border border-slate-300 px-3 py-2"
                  />
                </div>
                <div>
                  <label className="block font-semibold text-slate-600 mb-1">Gender</label>
                  <select
                    value={profileModal.data.gender}
                    onChange={(e) =>
                      setProfileModal((m) => ({
                        ...m,
                        data: { ...m.data, gender: e.target.value },
                      }))
                    }
                    className="w-full rounded-lg border border-slate-300 px-3 py-2"
                  >
                    <option value="male">Male</option>
                    <option value="female">Female</option>
                    <option value="other">Other</option>
                  </select>
                </div>
              </div>

              <div>
                <label className="block font-semibold text-slate-600 mb-1">
                  ABHA Address (Optional, e.g., name@abdm or name@sbx)
                </label>
                <input
                  type="text"
                  value={profileModal.data.abha_address}
                  onChange={(e) =>
                    setProfileModal((m) => ({
                      ...m,
                      data: { ...m.data, abha_address: e.target.value },
                    }))
                  }
                  className="w-full rounded-lg border border-slate-300 px-3 py-2 font-mono"
                  placeholder="rajesh.sharma@abdm"
                />
              </div>

              {Number(profileModal.data.age) < 18 && (
                <label className="flex items-start gap-2 bg-amber-50 border border-amber-200 rounded-xl p-3 text-[11px] text-amber-900">
                  <input
                    type="checkbox"
                    checked={profileModal.data.parental_consent}
                    onChange={(e) =>
                      setProfileModal((m) => ({
                        ...m,
                        data: { ...m.data, parental_consent: e.target.checked },
                      }))
                    }
                    className="mt-0.5"
                  />
                  <span>
                    I confirm verifiable parental/guardian consent for this minor profile under
                    India&apos;s DPDP Rules.
                  </span>
                </label>
              )}

              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setProfileModal(null)}
                  className="px-4 py-2 rounded-xl border border-slate-300 font-semibold text-slate-700 hover:bg-slate-50"
                >
                  {profileModal.isMandatory ? 'Skip for Now' : 'Cancel'}
                </button>
                <button
                  type="submit"
                  className="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 text-white font-semibold"
                >
                  {profileModal.mode === 'CREATE' ? 'Create Profile' : 'Save Changes'}
                </button>
              </div>
            </div>
          </form>
        </div>
      )}

      {/* ================================================================== */}
      {/* MODAL 3: 75% FUZZY NAME MATCH HITL CONFIRMATION                    */}
      {/* ================================================================== */}
      {hitlModal && (
        <div className="fixed inset-0 z-50 bg-slate-900/60 flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-md w-full shadow-2xl border border-slate-200 p-5 space-y-4 text-xs">
            <div className="flex items-center gap-2 text-blue-800">
              <Shield className="w-5 h-5" />
              <h3 className="text-sm font-bold">
                Confirm Profile Mapping ({hitlModal.bestScore}% Match)
              </h3>
            </div>
            <p className="text-slate-600">
              Report name <strong>&quot;{hitlModal.extractedName}&quot;</strong> did not match 100%
              ({hitlModal.reason}). Select the exact profile to map this report:
            </p>
            <div className="space-y-2">
              {hitlModal.candidates.map((cand) => (
                <label
                  key={cand.profile_id}
                  className={`flex items-center justify-between p-3 rounded-xl border cursor-pointer ${
                    hitlModal.chosenProfileId === cand.profile_id
                      ? 'bg-blue-50 border-blue-500'
                      : 'border-slate-200'
                  }`}
                >
                  <div className="flex items-center gap-2">
                    <input
                      type="radio"
                      name="hitlProfile"
                      checked={hitlModal.chosenProfileId === cand.profile_id}
                      onChange={() =>
                        setHitlModal((h) => ({ ...h, chosenProfileId: cand.profile_id }))
                      }
                    />
                    <div>
                      <div className="font-bold text-slate-900">{cand.full_name}</div>
                      <div className="text-[11px] text-slate-500 font-mono">{cand.profile_id}</div>
                    </div>
                  </div>
                  <span className="font-bold text-blue-700">{cand.score}%</span>
                </label>
              ))}
            </div>
            <div className="flex justify-end gap-2">
              <button
                onClick={() => setHitlModal(null)}
                className="px-4 py-2 rounded-xl border border-slate-300 font-semibold"
              >
                Cancel
              </button>
              <button
                onClick={confirmHitlMapping}
                className="px-4 py-2 rounded-xl bg-blue-600 text-white font-semibold"
              >
                Confirm &amp; Deduplicate
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}