import React, { useState, useMemo, useEffect, useCallback, useRef } from 'react';
import {
  Activity,
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Clock,
  Cloud,
  Download,
  Edit3,
  FileText,
  FileUp,
  Globe,
  HeartPulse,
  LogOut,
  Moon,
  Plus,
  RefreshCw,
  RotateCcw,
  Search,
  Settings,
  Shield,
  ShieldAlert,
  ShieldCheck,
  Sparkles,
  Sun,
  Trash2,
  TrendingDown,
  TrendingUp,
  Type,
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

const ENV_API_BASE = getRuntimeApiBase();
const API_BASE = ENV_API_BASE || '/api';
const DEFAULT_MODE = 'LIVE';

// Admin password that unlocks Interactive Demo mode (override at runtime or build time).
// Note: this is a UI gate only. Anything shipped to the browser can be read by users.
const getDemoAdminPassword = () => {
  if (typeof window !== 'undefined' && window.__MEDSAAR_DEMO_PASSWORD__) {
    return window.__MEDSAAR_DEMO_PASSWORD__;
  }
  if (typeof process !== 'undefined' && process.env && process.env.VITE_DEMO_ADMIN_PASSWORD) {
    return process.env.VITE_DEMO_ADMIN_PASSWORD;
  }
  return 'Satya123#';
};
const SOFT_DELETE_DAYS = 30;
const FIREBASE_SDK_VERSION = '10.14.1';

const APP_BRAND_TITLE = 'MedSaar — Clinical Lab Report Vault & Longitudinal Biomarker Analyzer';
const APP_META_DESCRIPTION =
  'MedSaar is a Zero-PII encrypted family health record vault and longitudinal lab report analyzer. Upload blood reports from any diagnostic lab or pull via ABDM/ABHA to track biomarker trends over time, flag recurring out-of-range values, and export physician-ready clinical PDFs.';

const MANDATORY_DISCLAIMER =
  'DISCLAIMER: AI-Generated Analytical Summary — Validate with a Verified Medical Practitioner. MedSaar does NOT diagnose diseases or recommend medications/dosages.';

// ============================================================================
// UI PREFERENCES: DARK/LIGHT THEME, FONT FAMILY/SIZE & MULTI-LANGUAGE SUPPORT
// ============================================================================
const DEFAULT_UI_PREFS = {
  theme: 'dark', // Default to Dark Clinical Theme after login
  font_family: 'sans', // sans | serif | mono
  font_size: 'md', // sm | md | lg
  language: 'en', // en | hi | bn | or | ta
};

const FONT_FAMILY_OPTIONS = [
  { value: 'sans', label: 'Modern Sans', sample: 'Clean clinical readability', css: 'ui-sans-serif, system-ui, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif' },
  { value: 'serif', label: 'Editorial Serif', sample: 'Classic report typography', css: 'ui-serif, Georgia, Cambria, "Times New Roman", Times, serif' },
  { value: 'mono', label: 'Clinical Mono', sample: 'Aligned numeric lab data', css: 'ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace' },
];

const FONT_SIZE_OPTIONS = [
  { value: 'sm', label: 'Compact', scale: '0.94' },
  { value: 'md', label: 'Standard', scale: '1' },
  { value: 'lg', label: 'Large', scale: '1.08' },
];

const LANGUAGE_OPTIONS = [
  { value: 'en', label: 'English', native: 'English' },
  { value: 'hi', label: 'Hindi', native: 'हिन्दी' },
  { value: 'bn', label: 'Bengali', native: 'বাংলা' },
  { value: 'or', label: 'Odia', native: 'ଓଡ଼ିଆ' },
  { value: 'ta', label: 'Tamil', native: 'தமிழ்' },
];

const I18N_STRINGS = {
  en: {
    headerSubtitle: 'Centralized Family Lab Vault • Longitudinal Biomarker Trends & Physician-Ready Doctor PDF Export',
    sync: 'Sync',
    doctorPdf: 'Doctor PDF',
    signOut: 'Sign Out',
    settings: 'Settings',
    switchToLight: 'Light Mode',
    switchToDark: 'Dark Mode',
    familyProfiles: 'Family Profiles',
    familyProfilesDesc: 'Select a profile to inspect deduplicated lab trends, upload a report directly to auto-create a profile, or restore soft-deleted profiles within 30 days.',
    newProfile: 'New Profile',
    editProfile: 'Edit Profile',
    deleteProfile: 'Delete Profile',
    restore: 'Restore',
    tabTrends: 'Longitudinal Trends',
    tabVault: 'Reports Vault',
    tabUpload: 'Upload / Live ABHA Pull',
    recurringTitle: 'Recurring Out-of-Range Parameters',
    uploadFirstTitle: 'Upload Your First Lab Report (Auto-Creates Profile)',
    uploadCardTitle: '1. Upload Scan / PDF / Partner Report',
    abdmCardTitle: '2. ABDM / ABHA FHIR R4 Report Pull',
    settingsTitle: 'Display & Profile Preferences',
    settingsSubtitle: 'Customize theme, typography, and language. Saved directly to the active profile.',
    themeLabel: 'Color Theme',
    fontFamilyLabel: 'Font Style',
    fontSizeLabel: 'Text Size',
    languageLabel: 'Display Language',
    savePrefs: 'Save Preferences',
    cancel: 'Cancel',
    disclaimer: MANDATORY_DISCLAIMER,
  },
  hi: {
    headerSubtitle: 'केंद्रीकृत परिवार लैब वॉल्ट • दीर्घकालिक बायोमार्कर रुझान और डॉक्टर पीडीएफ रिपोर्ट',
    sync: 'सिंक करें',
    doctorPdf: 'डॉक्टर PDF',
    signOut: 'लॉग आउट',
    settings: 'सेटिंग्स',
    switchToLight: 'लाइट मोड',
    switchToDark: 'डार्क मोड',
    familyProfiles: 'परिवार प्रोफ़ाइल',
    familyProfilesDesc: 'लैब रुझान देखने के लिए प्रोफ़ाइल चुनें, नई प्रोफ़ाइल बनाने के लिए सीधे रिपोर्ट अपलोड करें, या 30 दिनों के भीतर हटाई गई प्रोफ़ाइल पुनर्स्थापित करें।',
    newProfile: 'नई प्रोफ़ाइल',
    editProfile: 'प्रोफ़ाइल संपादित करें',
    deleteProfile: 'प्रोफ़ाइल हटाएं',
    restore: 'पुनर्स्थापित करें',
    tabTrends: 'दीर्घकालिक रुझान',
    tabVault: 'रिपोर्ट वॉल्ट',
    tabUpload: 'अपलोड / लाइव ABHA पुल',
    recurringTitle: 'बार-बार सामान्य सीमा से बाहर पैरामीटर',
    uploadFirstTitle: 'अपनी पहली लैब रिपोर्ट अपलोड करें (प्रोफ़ाइल स्वतः बनेगी)',
    uploadCardTitle: '1. स्कैन / PDF / पार्टनर रिपोर्ट अपलोड करें',
    abdmCardTitle: '2. ABDM / ABHA FHIR R4 रिपोर्ट पुल',
    settingsTitle: 'डिस्प्ले और प्रोफ़ाइल प्राथमिकताएं',
    settingsSubtitle: 'थीम, फ़ॉन्ट और भाषा बदलें। यह सक्रिय प्रोफ़ाइल में सहेजा जाएगा।',
    themeLabel: 'रंग थीम',
    fontFamilyLabel: 'फ़ॉन्ट शैली',
    fontSizeLabel: 'टेक्स्ट का आकार',
    languageLabel: 'भाषा',
    savePrefs: 'प्राथमिकताएं सहेजें',
    cancel: 'रद्द करें',
    disclaimer: 'अस्वीकरण: AI-जनित विश्लेषणात्मक सारांश — किसी सत्यापित चिकित्सक से पुष्टि करें। MedSaar किसी बीमारी का निदान या दवा/खुराक की सलाह नहीं देता।',
  },
  bn: {
    headerSubtitle: 'কেন্দ্রীভূত পারিবারিক ল্যাব ভল্ট • দীর্ঘমেয়াদী বায়োমার্কার প্রবণতা ও ডাক্তার PDF রিপোর্ট',
    sync: 'সিঙ্ক',
    doctorPdf: 'ডাক্তার PDF',
    signOut: 'সাইন আউট',
    settings: 'সেটিংস',
    switchToLight: 'লাইট মোড',
    switchToDark: 'ডার্ক মোড',
    familyProfiles: 'পারিবারিক প্রোফাইল',
    familyProfilesDesc: 'ল্যাব ট্রেন্ড দেখতে একটি প্রোফাইল নির্বাচন করুন, সরাসরি রিপোর্ট আপলোড করে প্রোফাইল তৈরি করুন বা ৩০ দিনের মধ্যে মুছে ফেলা প্রোফাইল পুনরুদ্ধার করুন।',
    newProfile: 'নতুন প্রোফাইল',
    editProfile: 'প্রোফাইল সম্পাদনা',
    deleteProfile: 'প্রোফাইল মুছুন',
    restore: 'পুনরুদ্ধার',
    tabTrends: 'দীর্ঘমেয়াদী প্রবণতা',
    tabVault: 'রিপোর্ট ভল্ট',
    tabUpload: 'আপলোড / লাইভ ABHA পুল',
    recurringTitle: 'বারবার স্বাভাবিক সীমার বাইরের প্যারামিটার',
    uploadFirstTitle: 'আপনার প্রথম ল্যাব রিপোর্ট আপলোড করুন (প্রোফাইল স্বয়ংক্রিয় তৈরি হবে)',
    uploadCardTitle: '১. স্ক্যান / PDF / পার্টনার রিপোর্ট আপলোড',
    abdmCardTitle: '২. ABDM / ABHA FHIR R4 রিপোর্ট পুল',
    settingsTitle: 'ডিসপ্লে ও প্রোফাইল পছন্দসমূহ',
    settingsSubtitle: 'থিম, ফন্ট এবং ভাষা কাস্টমাইজ করুন। এটি সক্রিয় প্রোফাইলে সংরক্ষিত হবে।',
    themeLabel: 'কালার থিম',
    fontFamilyLabel: 'ফন্ট স্টাইল',
    fontSizeLabel: 'টেক্সট সাইজ',
    languageLabel: 'ভাষা',
    savePrefs: 'পছন্দ সংরক্ষণ করুন',
    cancel: 'বাতিল',
    disclaimer: 'অস্বীকৃতি: AI-উৎপন্ন বিশ্লেষণাত্মক সারাংশ — যাচাইকৃত চিকিৎসকের সাথে যাচাই করুন। MedSaar কোনো রোগ নির্ণয় বা ওষুধের পরামর্শ দেয় না।',
  },
  or: {
    headerSubtitle: 'କେନ୍ଦ୍ରୀକୃତ ପାରିବାରିକ ଲ୍ୟାବ୍ ଭଲ୍ଟ • ଦୀର୍ଘକାଳୀନ ବାୟୋମାର୍କର୍ ଧାରା ଏବଂ ଡାକ୍ତର PDF ରିପୋର୍ଟ',
    sync: 'ସିଙ୍କ୍',
    doctorPdf: 'ଡାକ୍ତର PDF',
    signOut: 'ସାଇନ୍ ଆଉଟ୍',
    settings: 'ସେଟିଂସ୍',
    switchToLight: 'ଲାଇଟ୍ ମୋଡ୍',
    switchToDark: 'ଡାର୍କ୍ ମୋଡ୍',
    familyProfiles: 'ପାରିବାରିକ ପ୍ରୋଫାଇଲ୍',
    familyProfilesDesc: 'ଲ୍ୟାବ୍ ଧାରା ଦେଖିବାକୁ ପ୍ରୋଫାଇଲ୍ ବାଛନ୍ତୁ, ସିଧାସଳଖ ରିପୋର୍ଟ ଅପଲୋଡ୍ କରି ପ୍ରୋଫାଇଲ୍ ତିଆରି କରନ୍ତୁ କିମ୍ବା ୩୦ ଦିନ ମଧ୍ୟରେ ପୁନରୁଦ୍ଧାର କରନ୍ତୁ।',
    newProfile: 'ନୂତନ ପ୍ରୋଫାଇଲ୍',
    editProfile: 'ସମ୍ପାଦନା',
    deleteProfile: 'ବିଲୋପ କରନ୍ତୁ',
    restore: 'ପୁନରୁଦ୍ଧାର',
    tabTrends: 'ଦୀର୍ଘକାଳୀନ ଧାରା',
    tabVault: 'ରିପୋର୍ଟ ଭଲ୍ଟ',
    tabUpload: 'ଅପଲୋଡ୍ / ABHA ପୁଲ୍',
    recurringTitle: 'ବାରମ୍ବାର ସୀମା ବାହାରେ ଥିବା ପାରାମିଟର୍',
    uploadFirstTitle: 'ଆପଣଙ୍କର ପ୍ରଥମ ଲ୍ୟାବ୍ ରିପୋର୍ଟ ଅପଲୋଡ୍ କରନ୍ତୁ',
    uploadCardTitle: '୧. ସ୍କାନ୍ / PDF / ପାର୍ଟନର୍ ରିପୋର୍ଟ ଅପଲୋଡ୍',
    abdmCardTitle: '୨. ABDM / ABHA FHIR R4 ରିପୋର୍ଟ ପୁଲ୍',
    settingsTitle: 'ଡିସପ୍ଲେ ଏବଂ ପ୍ରୋଫାଇଲ୍ ପସନ୍ଦ',
    settingsSubtitle: 'ଥିମ୍, ଫଣ୍ଟ୍ ଏବଂ ଭାଷା ପରିବର୍ତ୍ତନ କରନ୍ତୁ। ଏହା ସକ୍ରିୟ ପ୍ରୋଫାଇଲରେ ସଂରକ୍ଷିତ ହେବ।',
    themeLabel: 'ରଙ୍ଗ ଥିମ୍',
    fontFamilyLabel: 'ଫଣ୍ଟ୍ ଶୈଳୀ',
    fontSizeLabel: 'ଅକ୍ଷର ଆକାର',
    languageLabel: 'ଭାଷା',
    savePrefs: 'ପସନ୍ଦ ସଂରକ୍ଷଣ କରନ୍ତୁ',
    cancel: 'ବାତିଲ୍',
    disclaimer: 'ଅସ୍ୱୀକୃତି: AI-ନିର୍ମିତ ବିଶ୍ଳେଷଣାତ୍ମକ ସାରାଂଶ — ଜଣେ ପ୍ରମାଣିତ ଡାକ୍ତରଙ୍କ ସହ ଯାଞ୍ଚ କରନ୍ତୁ। MedSaar ରୋଗ ନିର୍ଣ୍ଣୟ କିମ୍ବା ଔଷଧ ପରାମର୍ଶ ଦିଏ ନାହିଁ।',
  },
  ta: {
    headerSubtitle: 'மையப்படுத்தப்பட்ட குடும்ப ஆய்வக பெட்டகம் • நீண்டகால பயோமார்க்கர் போக்குகள் & மருத்துவர் PDF',
    sync: 'ஒத்திசை',
    doctorPdf: 'மருத்துவர் PDF',
    signOut: 'வெளியேறு',
    settings: 'அமைப்புகள்',
    switchToLight: 'ஒளி பயன்முறை',
    switchToDark: 'இருண்ட பயன்முறை',
    familyProfiles: 'குடும்ப சுயவிவரங்கள்',
    familyProfilesDesc: 'ஆய்வக போக்குகளைப் பார்க்க ஒரு சுயவிவரத்தைத் தேர்ந்தெடுக்கவும் அல்லது அறிக்கையை நேரடியாகப் பதிவேற்றவும்.',
    newProfile: 'புதிய சுயவிவரம்',
    editProfile: 'திருத்து',
    deleteProfile: 'நீக்கு',
    restore: 'மீட்டெடு',
    tabTrends: 'நீண்டகால போக்குகள்',
    tabVault: 'அறிக்கை பெட்டகம்',
    tabUpload: 'பதிவேற்றம் / ABHA',
    recurringTitle: 'தொடர்ந்து வரம்பிற்கு வெளியே உள்ள அளவுருக்கள்',
    uploadFirstTitle: 'உங்கள் முதல் ஆய்வக அறிக்கையைப் பதிவேற்றவும்',
    uploadCardTitle: '1. ஸ்கேன் / PDF / அறிக்கை பதிவேற்றம்',
    abdmCardTitle: '2. ABDM / ABHA FHIR R4 அறிக்கை பெறுதல்',
    settingsTitle: 'காட்சி & சுயவிவர விருப்பங்கள்',
    settingsSubtitle: 'தீம், எழுத்துரு மற்றும் மொழியைத் தேர்வுசெய்து சுயவிவரத்தில் சேமிக்கவும்.',
    themeLabel: 'வண்ண தீம்',
    fontFamilyLabel: 'எழுத்துரு பாணி',
    fontSizeLabel: 'எழுத்து அளவு',
    languageLabel: 'மொழி',
    savePrefs: 'விருப்பங்களை சேமி',
    cancel: 'ரத்து செய்',
    disclaimer: 'மறுப்பு: AI உருவாக்கிய பகுப்பாய்வு சுருக்கம் — சான்றளிக்கப்பட்ட மருத்துவரிடம் சரிபார்க்கவும். MedSaar நோய் கண்டறிதல் அல்லது மருந்து பரிந்துரை வழங்காது.',
  },
};

const sanitizeUiPrefs = (raw) => {
  const src = raw && typeof raw === 'object' ? raw : {};
  return {
    theme: src.theme === 'light' || src.theme === 'dark' ? src.theme : DEFAULT_UI_PREFS.theme,
    font_family: ['sans', 'serif', 'mono'].includes(src.font_family)
      ? src.font_family
      : DEFAULT_UI_PREFS.font_family,
    font_size: ['sm', 'md', 'lg'].includes(src.font_size)
      ? src.font_size
      : DEFAULT_UI_PREFS.font_size,
    language: ['en', 'hi', 'bn', 'or', 'ta'].includes(src.language)
      ? src.language
      : DEFAULT_UI_PREFS.language,
  };
};

const loadLocalUiPrefs = (profileId) => {
  if (typeof window === 'undefined' || !window.localStorage) return DEFAULT_UI_PREFS;
  try {
    const specific = profileId ? window.localStorage.getItem(`medsaar_prefs_${profileId}`) : null;
    if (specific) return sanitizeUiPrefs(JSON.parse(specific));
    const fallback = window.localStorage.getItem('medsaar_prefs_default');
    if (fallback) return sanitizeUiPrefs(JSON.parse(fallback));
  } catch {
    // Ignore storage read errors
  }
  return DEFAULT_UI_PREFS;
};

const saveLocalUiPrefs = (profileId, prefs) => {
  if (typeof window === 'undefined' || !window.localStorage) return;
  try {
    const clean = sanitizeUiPrefs(prefs);
    const jsonStr = JSON.stringify(clean);
    if (profileId) window.localStorage.setItem(`medsaar_prefs_${profileId}`, jsonStr);
    window.localStorage.setItem('medsaar_prefs_default', jsonStr);
  } catch {
    // Ignore storage quota errors
  }
};

// Scoped Dark Clinical Theme & Font Scale Stylesheet
const WORKSPACE_THEME_CSS = `
  .medsaar-dark {
    background-color: #0b1120 !important;
    color: #f1f5f9 !important;
    color-scheme: dark;
  }
  .medsaar-dark header {
    background-color: rgba(15, 23, 42, 0.94) !important;
    border-color: #1e293b !important;
  }
  .medsaar-dark .bg-white,
  .medsaar-dark .bg-white\\/95 {
    background-color: #111827 !important;
  }
  .medsaar-dark .bg-slate-50,
  .medsaar-dark .bg-slate-50\\/70,
  .medsaar-dark .hover\\:bg-slate-50:hover,
  .medsaar-dark .hover\\:bg-slate-50\\/80:hover,
  .medsaar-dark .hover\\:bg-slate-50\\/60:hover {
    background-color: #0f172a !important;
  }
  .medsaar-dark .bg-slate-100,
  .medsaar-dark .bg-slate-100\\/70,
  .medsaar-dark .bg-slate-100\\/80,
  .medsaar-dark .bg-slate-100\\/90,
  .medsaar-dark .hover\\:bg-slate-100:hover {
    background-color: #1e293b !important;
  }
  .medsaar-dark .bg-slate-200,
  .medsaar-dark .bg-slate-200\\/80,
  .medsaar-dark .hover\\:bg-slate-200:hover {
    background-color: #334155 !important;
  }
  .medsaar-dark .border-slate-100,
  .medsaar-dark .border-slate-200,
  .medsaar-dark .border-slate-200\\/70,
  .medsaar-dark .border-slate-200\\/80,
  .medsaar-dark .border-slate-300,
  .medsaar-dark .border-slate-400 {
    border-color: #273449 !important;
  }
  .medsaar-dark .divide-slate-100 > :not([hidden]) ~ :not([hidden]),
  .medsaar-dark .divide-slate-200 > :not([hidden]) ~ :not([hidden]) {
    border-color: #1e293b !important;
  }
  .medsaar-dark .text-slate-900,
  .medsaar-dark .text-slate-800 {
    color: #f8fafc !important;
  }
  .medsaar-dark .text-slate-700 {
    color: #e2e8f0 !important;
  }
  .medsaar-dark .text-slate-600 {
    color: #cbd5e1 !important;
  }
  .medsaar-dark .text-slate-500 {
    color: #94a3b8 !important;
  }
  .medsaar-dark .text-slate-400 {
    color: #64748b !important;
  }
  /* Clinical Tinted Surfaces in Dark Mode */
  .medsaar-dark .bg-amber-50 {
    background-color: rgba(120, 53, 15, 0.32) !important;
    border-color: rgba(217, 119, 6, 0.45) !important;
  }
  .medsaar-dark .text-amber-950,
  .medsaar-dark .text-amber-900 {
    color: #fde68a !important;
  }
  .medsaar-dark .bg-blue-50,
  .medsaar-dark .bg-blue-50\\/70,
  .medsaar-dark .bg-blue-50\\/50,
  .medsaar-dark .bg-blue-50\\/40 {
    background-color: rgba(30, 58, 138, 0.3) !important;
  }
  .medsaar-dark .border-blue-200,
  .medsaar-dark .border-blue-300 {
    border-color: rgba(59, 130, 246, 0.4) !important;
  }
  .medsaar-dark .text-blue-950,
  .medsaar-dark .text-blue-900,
  .medsaar-dark .text-blue-800,
  .medsaar-dark .text-blue-700 {
    color: #93c5fd !important;
  }
  .medsaar-dark .bg-blue-100 {
    background-color: rgba(37, 99, 235, 0.28) !important;
  }
  .medsaar-dark .bg-red-50,
  .medsaar-dark .bg-red-50\\/40 {
    background-color: rgba(127, 29, 29, 0.3) !important;
  }
  .medsaar-dark .border-red-100,
  .medsaar-dark .border-red-200 {
    border-color: rgba(239, 68, 68, 0.4) !important;
  }
  .medsaar-dark .text-red-950,
  .medsaar-dark .text-red-900,
  .medsaar-dark .text-red-800,
  .medsaar-dark .text-red-700 {
    color: #fca5a5 !important;
  }
  .medsaar-dark .bg-red-100 {
    background-color: rgba(220, 38, 38, 0.28) !important;
  }
  .medsaar-dark .bg-emerald-50 {
    background-color: rgba(6, 78, 59, 0.34) !important;
  }
  .medsaar-dark .border-emerald-200 {
    border-color: rgba(16, 185, 129, 0.4) !important;
  }
  .medsaar-dark .text-emerald-950,
  .medsaar-dark .text-emerald-900,
  .medsaar-dark .text-emerald-800,
  .medsaar-dark .text-emerald-700 {
    color: #6ee7b7 !important;
  }
  .medsaar-dark .bg-emerald-100 {
    background-color: rgba(16, 185, 129, 0.25) !important;
  }
  .medsaar-dark .bg-indigo-50 {
    background-color: rgba(49, 46, 129, 0.35) !important;
  }
  .medsaar-dark input:not([type="checkbox"]):not([type="radio"]):not([type="file"]),
  .medsaar-dark select {
    background-color: #0f172a !important;
    color: #f8fafc !important;
    border-color: #334155 !important;
  }
  .medsaar-dark input::placeholder {
    color: #64748b !important;
  }
  .medsaar-dark .bg-slate-900.text-white {
    background-color: #2563eb !important;
    color: #ffffff !important;
  }
  .medsaar-dark .bg-slate-900.text-white:hover {
    background-color: #1d4ed8 !important;
  }
`;

// Phone layout (below Tailwind's `sm` breakpoint). Desktop and tablet are unaffected.
const MOBILE_QUERY = '(max-width: 639px)';
const MOBILE_CSS = `
  @media ${MOBILE_QUERY} {
    /* 16px stops iOS from zooming into a focused field; 40px gives a comfortable tap target */
    input:not([type="checkbox"]):not([type="radio"]), select, textarea { font-size: 16px !important; }
    button, select, input:not([type="checkbox"]):not([type="radio"]) { min-height: 40px; }
    input[type="file"] { width: 100%; }
    input[type="checkbox"], input[type="radio"] { width: 18px; height: 18px; flex-shrink: 0; }

    /* Pop-ups become bottom sheets that scroll inside the screen */
    .ms-overlay { align-items: flex-end; padding: 0; }
    .ms-overlay > * { max-width: 100%; max-height: 92dvh; overflow-y: auto; border-radius: 1rem 1rem 0 0; }
    .ms-overlay .ms-sheet-body { max-height: none; }

    .ms-toast { left: 0.75rem; right: 0.75rem; bottom: 0.75rem; max-width: none; justify-content: space-between; }

    /* Wide tables become one card per row */
    .ms-stack, .ms-stack > tbody, .ms-stack > tbody > tr, .ms-stack > tbody > tr > td { display: block; width: 100%; }
    .ms-stack > thead { display: none; }
    .ms-stack > tbody > tr { padding: 0.5rem 0; }
    .ms-stack > tbody > tr > td { padding: 0.25rem 0.75rem; text-align: left; white-space: normal; overflow-wrap: anywhere; }
    .ms-stack > tbody > tr > td[data-label] { display: grid; grid-template-columns: 6.5rem minmax(0, 1fr); column-gap: 0.5rem; }
    .ms-stack > tbody > tr > td[data-label]::before {
      content: attr(data-label); grid-column: 1; grid-row: 1 / span 3;
      font-size: 10px; font-weight: 700; text-transform: uppercase; opacity: 0.6;
    }
    .ms-stack > tbody > tr > td[data-label] > * { grid-column: 2; justify-self: start; max-width: 100%; }
    .ms-stack > tbody > tr > td[data-nolabel] { display: none; }
  }
`;

const useIsMobile = () => {
  const [isMobile, setIsMobile] = useState(
    () => typeof window !== 'undefined' && Boolean(window.matchMedia?.(MOBILE_QUERY).matches)
  );
  useEffect(() => {
    const mq = window.matchMedia?.(MOBILE_QUERY);
    if (!mq) return undefined;
    const onChange = (e) => setIsMobile(e.matches);
    mq.addEventListener('change', onChange);
    return () => mq.removeEventListener('change', onChange);
  }, []);
  return isMobile;
};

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
  if (typeof window !== 'undefined' && window.__FIREBASE_CONFIG__?.apiKey) {
    return window.__FIREBASE_CONFIG__;
  }

  try {
    const res = await fetch('/__/firebase/init.json', { cache: 'no-store' });
    if (res.ok) {
      const cfg = await res.json();
      if (cfg && cfg.apiKey) return cfg;
    }
  } catch {
    // Fall through to env variables for localhost development
  }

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

const SPECIALIST_MAP = {
  HbA1c: 'Endocrinologist / Diabetologist',
  'Fasting Blood Glucose': 'Endocrinologist / General Physician',
  'Postprandial Blood Glucose': 'Endocrinologist / General Physician',
  'Random Blood Glucose': 'Endocrinologist / General Physician',
  'Total Cholesterol': 'Cardiologist / General Physician',
  'LDL Cholesterol': 'Cardiologist / General Physician',
  'HDL Cholesterol': 'Cardiologist / General Physician',
  Triglycerides: 'Cardiologist / General Physician',
  TSH: 'Endocrinologist',
  'Total T3': 'Endocrinologist',
  'Total T4': 'Endocrinologist',
  'Free T3': 'Endocrinologist',
  'Free T4': 'Endocrinologist',
  Hemoglobin: 'Hematologist / General Physician',
  'Total Leucocyte Count (WBC)': 'Hematologist / General Physician',
  'RBC Count': 'Hematologist / General Physician',
  'Platelet Count': 'Hematologist / General Physician',
  'Hematocrit (PCV)': 'Hematologist / General Physician',
  Creatinine: 'Nephrologist',
  'Blood Urea': 'Nephrologist',
  'Blood Urea Nitrogen (BUN)': 'Nephrologist',
  eGFR: 'Nephrologist',
  'Uric Acid': 'Rheumatologist / General Physician',
  'ALT (SGPT)': 'Gastroenterologist / Hepatologist',
  'AST (SGOT)': 'Gastroenterologist / Hepatologist',
  'Alkaline Phosphatase (ALP)': 'Gastroenterologist / Hepatologist',
  GGT: 'Gastroenterologist / Hepatologist',
  'Total Bilirubin': 'Gastroenterologist / Hepatologist',
  'Direct Bilirubin': 'Gastroenterologist / Hepatologist',
  'Vitamin D (25-OH)': 'General Physician / Orthopedist',
  'Vitamin B12': 'General Physician / Neurologist',
  'Folate (Vitamin B9)': 'General Physician / Hematologist',
  Ferritin: 'Hematologist / General Physician',
  'Serum Iron': 'Hematologist / General Physician',
};

// ============================================================================
// FAMILY RELATIONSHIPS (MIRRORS THE RULES IN backend/app/main.py)
// ============================================================================
const RELATIONSHIP_OPTIONS = [
  { value: 'main', label: 'Main Profile (Self)', unique: true },
  { value: 'spouse', label: 'Spouse', unique: true },
  { value: 'father', label: 'Father', unique: true, gender: 'male', age: 'older' },
  { value: 'mother', label: 'Mother', unique: true, gender: 'female', age: 'older' },
  { value: 'father_in_law', label: 'Father-in-law', unique: true, gender: 'male', age: 'older' },
  { value: 'mother_in_law', label: 'Mother-in-law', unique: true, gender: 'female', age: 'older' },
  { value: 'son', label: 'Son', gender: 'male', age: 'younger' },
  { value: 'daughter', label: 'Daughter', gender: 'female', age: 'younger' },
  { value: 'brother', label: 'Brother', gender: 'male' },
  { value: 'sister', label: 'Sister', gender: 'female' },
];

// Relationship of one active profile, using the same fallbacks as the backend
const getRelationship = (profile, activeProfiles) => {
  if (!profile) return '';
  if (profile.relationship) return profile.relationship;
  if (profile.is_default) return 'main';
  const hasMain = activeProfiles.some((p) => p.relationship === 'main' || p.is_default);
  return !hasMain && activeProfiles[0]?.profile_id === profile.profile_id ? 'main' : '';
};

// Why an option cannot be picked right now ('' means it can)
const getRelationshipBlock = (option, activeProfiles, editingId) => {
  const others = activeProfiles.filter((p) => p.profile_id !== editingId);
  const editing = activeProfiles.find((p) => p.profile_id === editingId);
  if (others.length === 0) return option.value === 'main' ? '' : 'first profile must be Main';
  if (editing && getRelationship(editing, activeProfiles) === 'main') {
    return option.value === 'main' ? '' : 'Main Profile cannot be changed here';
  }
  if (option.unique && others.some((p) => getRelationship(p, activeProfiles) === option.value)) {
    return 'already added';
  }
  return '';
};

const getRelationshipError = ({ relationship, gender, age }, activeProfiles, editingId = null) => {
  const option = RELATIONSHIP_OPTIONS.find((o) => o.value === relationship);
  if (!option) return 'Select the relationship of this patient to the Main Profile.';
  const block = getRelationshipBlock(option, activeProfiles, editingId);
  if (block) return `${option.label} cannot be selected: ${block}.`;
  if (option.gender && gender !== option.gender) {
    return `Gender must be ${option.gender === 'male' ? 'Male' : 'Female'} for ${option.label}.`;
  }
  const main = activeProfiles.find(
    (p) => p.profile_id !== editingId && getRelationship(p, activeProfiles) === 'main'
  );
  if (main && option.age === 'older' && !(Number(age) > Number(main.age))) {
    return `${option.label} must be older than ${main.full_name} (age ${main.age}).`;
  }
  if (main && option.age === 'younger' && !(Number(age) < Number(main.age))) {
    return `${option.label} must be younger than ${main.full_name} (age ${main.age}).`;
  }
  return '';
};

function RelationshipSelect({ value, onChange, activeProfiles, editingId = null }) {
  return (
    <div>
      <label className="block font-semibold text-slate-600 mb-1">Relationship</label>
      <select
        required
        aria-label="Relationship"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2"
      >
        <option value="" disabled>
          Select relationship
        </option>
        {RELATIONSHIP_OPTIONS.map((opt) => {
          const block = getRelationshipBlock(opt, activeProfiles, editingId);
          return (
            <option key={opt.value} value={opt.value} disabled={Boolean(block)}>
              {opt.label}
              {block ? ` (${block})` : ''}
            </option>
          );
        })}
      </select>
    </div>
  );
}

// ============================================================================
// CLINICAL BIOMARKER CANONICALIZER (UNIFIES LAB NAME SYNONYMS & LOINC CODES)
// ============================================================================
const CANONICAL_BIOMARKERS = [
  {
    name: 'Vitamin B12',
    loincs: ['2132-9', '14685-2'],
    aliases: [
      'vitamin b12',
      'vit b12',
      'b12',
      'cyanocobalamin',
      'cobalamin',
      'vitamin b12 cyanocobalamin',
      'vitamin b12 level',
      'vitamin b12 active',
    ],
  },
  {
    name: 'Vitamin D (25-OH)',
    loincs: ['1989-3', '62292-8', '35365-6', '14635-7'],
    aliases: [
      'vitamin d',
      'vit d',
      'vitamin d3',
      'vit d3',
      'vitamin d total',
      'vitamin d 25 oh',
      '25 oh vitamin d',
      '25 hydroxy vitamin d',
      '25 hydroxyvitamin d',
      'vitamin d 25 hydroxy',
      '25 oh vit d',
      '25 oh cholecalciferol',
      'vitamin d 25 oh total',
    ],
  },
  {
    name: 'Folate (Vitamin B9)',
    loincs: ['2284-8'],
    aliases: ['folate', 'folic acid', 'vitamin b9', 'vit b9', 'folate vitamin b9'],
  },
  { name: 'Calcium', loincs: ['17861-6', '2000-8'], aliases: ['calcium', 'total calcium', 'calcium total'] },
  { name: 'Magnesium', loincs: ['19123-9'], aliases: ['magnesium'] },
  { name: 'Phosphorus', loincs: ['2777-1'], aliases: ['phosphorus', 'inorganic phosphorus', 'phosphate'] },
  {
    name: 'Total Leucocyte Count (WBC)',
    loincs: ['6690-2', '26464-8'],
    aliases: [
      'total leukocyte count',
      'total leukocyte count wbc',
      'total leukocyte count tlc',
      'leukocyte count',
      'total wbc count',
      'total wbc',
      'wbc count',
      'wbc',
      'tlc',
      'white blood cell count',
      'white blood cells',
      'white cell count',
      'total white blood cell count',
    ],
  },
  {
    name: 'Hemoglobin',
    loincs: ['718-7', '20509-6'],
    aliases: ['hemoglobin', 'hemoglobin hb', 'hb', 'hgb', 'hemoglobin hgb'],
  },
  {
    name: 'RBC Count',
    loincs: ['789-8', '26453-1'],
    aliases: ['rbc', 'rbc count', 'total rbc count', 'total rbc', 'red blood cell count', 'red blood cells', 'erythrocyte count'],
  },
  {
    name: 'Platelet Count',
    loincs: ['777-3', '26515-7'],
    aliases: ['platelet count', 'platelets', 'platelet', 'plt', 'thrombocyte count'],
  },
  {
    name: 'Hematocrit (PCV)',
    loincs: ['4544-3', '20570-8'],
    aliases: ['hematocrit', 'hematocrit pcv', 'pcv', 'hct', 'packed cell volume', 'packed cell volume pcv', 'pcv packed cell volume'],
  },
  { name: 'MCV', loincs: ['787-2'], aliases: ['mcv', 'mean corpuscular volume', 'mean cell volume', 'mean corpuscular volume mcv'] },
  { name: 'MCH', loincs: ['785-6'], aliases: ['mch', 'mean corpuscular hemoglobin', 'mean cell hemoglobin'] },
  { name: 'MCHC', loincs: ['786-4'], aliases: ['mchc', 'mean corpuscular hemoglobin concentration', 'mean corpuscular hb concentration'] },
  { name: 'RDW-CV', loincs: ['788-0'], aliases: ['rdw', 'rdw cv', 'red cell distribution width', 'red cell distribution width cv'] },
  { name: 'ESR', loincs: ['4537-7', '30341-2'], aliases: ['esr', 'erythrocyte sedimentation rate', 'erythrocyte sedimentation rate esr'] },
  { name: 'Neutrophils', loincs: ['770-8'], aliases: ['neutrophils', 'neutrophil', 'polymorphs', 'segmented neutrophils'] },
  { name: 'Lymphocytes', loincs: ['736-9'], aliases: ['lymphocytes', 'lymphocyte'] },
  { name: 'Monocytes', loincs: ['5905-5'], aliases: ['monocytes', 'monocyte'] },
  { name: 'Eosinophils', loincs: ['713-8'], aliases: ['eosinophils', 'eosinophil'] },
  { name: 'Basophils', loincs: ['706-2'], aliases: ['basophils', 'basophil'] },
  { name: 'Absolute Neutrophil Count', loincs: ['751-8'], aliases: ['absolute neutrophil count', 'absolute neutrophils', 'anc'] },
  { name: 'Absolute Lymphocyte Count', loincs: ['731-0'], aliases: ['absolute lymphocyte count', 'absolute lymphocytes', 'alc'] },
  { name: 'Absolute Eosinophil Count', loincs: ['711-2'], aliases: ['absolute eosinophil count', 'absolute eosinophils', 'aec'] },
  { name: 'Absolute Monocyte Count', loincs: ['742-7'], aliases: ['absolute monocyte count', 'absolute monocytes', 'amc'] },
  {
    name: 'HbA1c',
    loincs: ['4548-4', '17856-6', '4549-2'],
    aliases: ['hba1c', 'a1c', 'glycated hemoglobin', 'glycated hemoglobin hba1c', 'glycosylated hemoglobin', 'glycosylated hemoglobin hba1c', 'hb a1c'],
  },
  {
    name: 'Fasting Blood Glucose',
    loincs: ['1558-6'],
    aliases: ['fasting blood glucose', 'fasting blood sugar', 'fasting glucose', 'glucose fasting', 'blood sugar fasting', 'fasting plasma glucose', 'fbs', 'fpg', 'fasting blood sugar fbs'],
  },
  {
    name: 'Postprandial Blood Glucose',
    loincs: ['1521-4'],
    aliases: ['postprandial blood glucose', 'post prandial blood glucose', 'postprandial blood sugar', 'post prandial blood sugar', 'glucose pp', 'ppbs', 'blood sugar pp', 'pp blood sugar'],
  },
  {
    name: 'Random Blood Glucose',
    loincs: ['2339-0'],
    aliases: ['random blood glucose', 'random blood sugar', 'glucose random', 'blood sugar random', 'rbs'],
  },
  { name: 'Fasting Insulin', loincs: ['20448-7'], aliases: ['fasting insulin', 'insulin fasting'] },
  { name: 'Total Cholesterol', loincs: ['2093-3'], aliases: ['total cholesterol', 'cholesterol total', 'cholesterol'] },
  {
    name: 'LDL Cholesterol',
    loincs: ['13457-7', '18262-6', '2089-1'],
    aliases: ['ldl cholesterol', 'ldl', 'ldl c', 'ldl cholesterol direct', 'ldl direct', 'low density lipoprotein', 'low density lipoprotein cholesterol'],
  },
  {
    name: 'HDL Cholesterol',
    loincs: ['2085-9'],
    aliases: ['hdl cholesterol', 'hdl', 'hdl c', 'hdl cholesterol direct', 'hdl direct', 'high density lipoprotein', 'high density lipoprotein cholesterol'],
  },
  { name: 'VLDL Cholesterol', loincs: ['13458-5'], aliases: ['vldl cholesterol', 'vldl', 'vldl c', 'very low density lipoprotein'] },
  { name: 'Non-HDL Cholesterol', loincs: ['43396-1'], aliases: ['non hdl cholesterol', 'non hdl', 'non hdl c'] },
  { name: 'Triglycerides', loincs: ['2571-8'], aliases: ['triglycerides', 'triglyceride', 'tg', 'tgl'] },
  {
    name: 'TSH',
    loincs: ['3016-3', '11580-8'],
    aliases: ['tsh', 'thyroid stimulating hormone', 'thyroid stimulating hormone tsh', 'tsh ultrasensitive', 'ultrasensitive tsh', 'stsh', 'tsh 3rd generation'],
  },
  { name: 'Total T3', loincs: ['3053-6'], aliases: ['total t3', 't3', 't3 total', 'triiodothyronine', 'triiodothyronine t3'] },
  { name: 'Total T4', loincs: ['3026-2'], aliases: ['total t4', 't4', 't4 total', 'thyroxine', 'thyroxine t4'] },
  { name: 'Free T3', loincs: ['3051-0'], aliases: ['free t3', 'ft3', 'free triiodothyronine', 'free triiodothyronine ft3'] },
  { name: 'Free T4', loincs: ['3024-7'], aliases: ['free t4', 'ft4', 'free thyroxine', 'free thyroxine ft4'] },
  {
    name: 'ALT (SGPT)',
    loincs: ['1742-6'],
    aliases: ['alt', 'sgpt', 'alt sgpt', 'sgpt alt', 'alanine aminotransferase', 'alanine transaminase', 'alanine aminotransferase alt', 'alanine transaminase sgpt'],
  },
  {
    name: 'AST (SGOT)',
    loincs: ['1920-8'],
    aliases: ['ast', 'sgot', 'ast sgot', 'sgot ast', 'aspartate aminotransferase', 'aspartate transaminase', 'aspartate aminotransferase ast', 'aspartate transaminase sgot'],
  },
  { name: 'Alkaline Phosphatase (ALP)', loincs: ['6768-6'], aliases: ['alkaline phosphatase', 'alp', 'alkp', 'alkaline phosphatase alp'] },
  { name: 'GGT', loincs: ['2324-2'], aliases: ['ggt', 'ggtp', 'gamma glutamyl transferase', 'gamma gt', 'gamma glutamyl transpeptidase'] },
  { name: 'Total Bilirubin', loincs: ['1975-2'], aliases: ['total bilirubin', 'bilirubin total'] },
  { name: 'Direct Bilirubin', loincs: ['1968-7'], aliases: ['direct bilirubin', 'bilirubin direct', 'conjugated bilirubin'] },
  { name: 'Indirect Bilirubin', loincs: ['1971-1'], aliases: ['indirect bilirubin', 'bilirubin indirect', 'unconjugated bilirubin'] },
  { name: 'Total Protein', loincs: ['2885-2'], aliases: ['total protein', 'protein total', 'total proteins'] },
  { name: 'Albumin', loincs: ['1751-7'], aliases: ['albumin'] },
  { name: 'Globulin', loincs: ['10834-0'], aliases: ['globulin'] },
  { name: 'Albumin/Globulin Ratio', loincs: ['1759-0'], aliases: ['a g ratio', 'albumin globulin ratio', 'ag ratio'] },
  { name: 'Creatinine', loincs: ['2160-0'], aliases: ['creatinine', 'creatinine serum'] },
  { name: 'Blood Urea Nitrogen (BUN)', loincs: ['3094-0'], aliases: ['bun', 'blood urea nitrogen', 'blood urea nitrogen bun'] },
  { name: 'Blood Urea', loincs: ['3091-6'], aliases: ['urea', 'blood urea'] },
  { name: 'Uric Acid', loincs: ['3084-1'], aliases: ['uric acid'] },
  { name: 'eGFR', loincs: ['33914-3', '62238-1'], aliases: ['egfr', 'estimated gfr', 'gfr estimated', 'estimated glomerular filtration rate'] },
  { name: 'Sodium', loincs: ['2951-2'], aliases: ['sodium', 'na', 'sodium na'] },
  { name: 'Potassium', loincs: ['2823-3'], aliases: ['potassium', 'k', 'potassium k'] },
  { name: 'Chloride', loincs: ['2075-0'], aliases: ['chloride', 'cl', 'chloride cl'] },
  { name: 'Serum Iron', loincs: ['2498-4'], aliases: ['iron', 'serum iron'] },
  { name: 'Ferritin', loincs: ['2276-4'], aliases: ['ferritin'] },
  { name: 'TIBC', loincs: ['2500-7'], aliases: ['tibc', 'total iron binding capacity'] },
  { name: 'C-Reactive Protein (CRP)', loincs: ['1988-5'], aliases: ['crp', 'c reactive protein', 'c reactive protein crp', 'crp quantitative'] },
  { name: 'hs-CRP', loincs: ['30522-7'], aliases: ['hs crp', 'hscrp', 'high sensitivity crp', 'high sensitivity c reactive protein'] },
];

const _LOINC_TO_CANONICAL = new Map();
const _ALIAS_TO_CANONICAL = new Map();

const _normalizeRawTestToken = (str) =>
  (str || '')
    .toLowerCase()
    .replace(/leucocyte/g, 'leukocyte')
    .replace(/haemoglobin/g, 'hemoglobin')
    .replace(/haematocrit/g, 'hematocrit')
    .replace(/glycosylated/g, 'glycated')
    .replace(/oestrogen/g, 'estrogen')
    .replace(/anaemia/g, 'anemia')
    .replace(/\b([a-z])[\s\-_]+(\d+)\b/g, '$1$2')
    .replace(/[^a-z0-9]+/g, ' ')
    .replace(/\s+/g, ' ')
    .trim();

const _stripSampleQualifiers = (normStr) =>
  normStr
    .replace(/^(?:s|serum|plasma|whole blood|blood|quantitative|quant)\s+/g, '')
    .replace(/\s+(?:serum|plasma|whole blood|blood|quantitative|quant|level|levels|test)$/g, '')
    .trim();

for (const entry of CANONICAL_BIOMARKERS) {
  for (const code of entry.loincs) {
    _LOINC_TO_CANONICAL.set(code.toLowerCase(), entry);
  }
  const canonicalNorm = _normalizeRawTestToken(entry.name);
  _ALIAS_TO_CANONICAL.set(canonicalNorm, entry);
  _ALIAS_TO_CANONICAL.set(_stripSampleQualifiers(canonicalNorm), entry);
  for (const alias of entry.aliases) {
    const aNorm = _normalizeRawTestToken(alias);
    _ALIAS_TO_CANONICAL.set(aNorm, entry);
    _ALIAS_TO_CANONICAL.set(_stripSampleQualifiers(aNorm), entry);
  }
}

const PROTECTED_PAREN_QUALIFIERS = new Set([
  'direct',
  'indirect',
  'total',
  'free',
  'fasting',
  'pp',
  'postprandial',
  'random',
  'hdl',
  'ldl',
  'vldl',
  'igm',
  'igg',
  'iga',
  'abs',
  'absolute',
  'ratio',
]);

const canonicalizeBiomarker = (rawName, rawLoinc = '') => {
  const cleanRaw = (rawName || '').replace(/\s+/g, ' ').trim();
  const loincClean = (rawLoinc || '').trim();
  const validLoinc =
    loincClean && !['UNMAPPED', 'UNKNOWN', 'N/A', 'NONE'].includes(loincClean.toUpperCase())
      ? loincClean
      : '';

  if (validLoinc && _LOINC_TO_CANONICAL.has(validLoinc.toLowerCase())) {
    const hit = _LOINC_TO_CANONICAL.get(validLoinc.toLowerCase());
    return {
      canonicalName: hit.name,
      loincCode: hit.loincs[0],
      canonicalKey: `loinc:${hit.loincs[0]}`,
    };
  }

  const fullNorm = _normalizeRawTestToken(cleanRaw);
  const withoutParensRaw = cleanRaw.replace(/\([^)]*\)/g, ' ').replace(/\s+/g, ' ').trim();
  const withoutParensNorm = _normalizeRawTestToken(withoutParensRaw);

  const candidates = [
    fullNorm,
    _stripSampleQualifiers(fullNorm),
    withoutParensNorm,
    _stripSampleQualifiers(withoutParensNorm),
  ].filter(Boolean);

  for (const cand of candidates) {
    if (_ALIAS_TO_CANONICAL.has(cand)) {
      const hit = _ALIAS_TO_CANONICAL.get(cand);
      return {
        canonicalName: hit.name,
        loincCode: hit.loincs[0],
        canonicalKey: `loinc:${hit.loincs[0]}`,
      };
    }
  }

  const parenMatches = [...cleanRaw.matchAll(/\(([^)]+)\)/g)];
  for (const m of parenMatches) {
    const insideNorm = _normalizeRawTestToken(m[1]);
    if (insideNorm && !PROTECTED_PAREN_QUALIFIERS.has(insideNorm) && _ALIAS_TO_CANONICAL.has(insideNorm)) {
      const hit = _ALIAS_TO_CANONICAL.get(insideNorm);
      return {
        canonicalName: hit.name,
        loincCode: hit.loincs[0],
        canonicalKey: `loinc:${hit.loincs[0]}`,
      };
    }
  }

  let fallbackBase = cleanRaw;
  const trailingAcronym = fallbackBase.match(/^(.*?)\s*\(([A-Za-z0-9\-\s]{2,8})\)\s*$/);
  if (trailingAcronym) {
    const innerNorm = _normalizeRawTestToken(trailingAcronym[2]);
    const isShortAcronym = /^[A-Z0-9\-]{2,6}$/.test(trailingAcronym[2].trim());
    if (isShortAcronym && !PROTECTED_PAREN_QUALIFIERS.has(innerNorm)) {
      fallbackBase = trailingAcronym[1].trim();
    }
  }
  const fallbackKey =
    _stripSampleQualifiers(_normalizeRawTestToken(fallbackBase)) || fullNorm || cleanRaw.toLowerCase();

  return {
    canonicalName: cleanRaw || 'Unknown Parameter',
    loincCode: validLoinc,
    canonicalKey: validLoinc ? `loinc:${validLoinc.toLowerCase()}` : `name:${fallbackKey}`,
  };
};

// ============================================================================
// HELPERS: DATES, DEDUPLICATION, FUZZY MATCHING & TREND ENGINE
// ============================================================================
const getTodayYmd = () => {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, '0');
  const d = String(now.getDate()).padStart(2, '0');
  return `${y}-${m}-${d}`;
};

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

const formatDateTime = (isoStr) => {
  if (!isoStr) return '—';
  const d = new Date(isoStr);
  if (Number.isNaN(d.getTime())) return isoStr;
  return d.toLocaleString('en-IN', {
    day: '2-digit',
    month: 'short',
    year: 'numeric',
    hour: '2-digit',
    minute: '2-digit',
  });
};

const normalizeTextKey = (value) =>
  (value || '')
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, ' ')
    .trim();

const normalizeSourceKey = (_sourceType, sourceName) =>
  normalizeTextKey(sourceName || _sourceType || 'unknown');

const buildSourceDateDedupKey = (profileId, sourceType, sourceName, reportDate) => {
  const datePart = typeof reportDate === 'string' && reportDate.length >= 10 ? reportDate.slice(0, 10) : '';
  return `${(profileId || '').toLowerCase().trim()}::${normalizeSourceKey(sourceType, sourceName)}::${datePart}`;
};

// Duplicate rule (mirrors backend): same file name (unless the test dates differ),
// OR same test date with >=80% lab name match
const LAB_MATCH_THRESHOLD = 80;
const LAB_NOISE_WORDS = new Set([
  'pvt', 'private', 'ltd', 'limited', 'llp', 'inc', 'the', 'lab', 'labs', 'laboratory',
  'laboratories', 'diagnostic', 'diagnostics', 'centre', 'center',
]);

// Generic endings stripped even when glued to the name, e.g. "PathLabs" -> "Path"
const LAB_NOISE_SUFFIX =
  /(?<=...)(laboratories|laboratory|diagnostics|diagnostic|private|limited|centre|center|labs|lab|pvt|ltd|llp)$/;

const getLabCore = (tokens) => {
  let core = tokens.filter((t) => !LAB_NOISE_WORDS.has(t)).join('') || tokens.join('');
  while (LAB_NOISE_SUFFIX.test(core)) core = core.replace(LAB_NOISE_SUFFIX, '');
  return core;
};

const normalizeFileName = (name) =>
  (name || '')
    .replace(/^[0-9a-f]{16}_/, '')
    .replace(/[^a-zA-Z0-9._-]/g, '_')
    .slice(0, 100)
    .toLowerCase();

const levenshteinRatio = (a, b) => {
  if (!a || !b) return 0;
  let prev = Array.from({ length: b.length + 1 }, (_, j) => j);
  for (let i = 1; i <= a.length; i++) {
    const cur = [i];
    for (let j = 1; j <= b.length; j++) {
      cur.push(Math.min(prev[j] + 1, cur[j - 1] + 1, prev[j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1)));
    }
    prev = cur;
  }
  const longest = Math.max(a.length, b.length);
  return ((longest - prev[b.length]) * 100) / longest;
};

const getLabSimilarity = (a, b) => {
  const tokens = (s) => normalizeTextKey(s).split(' ').filter(Boolean);
  const ta = tokens(a);
  const tb = tokens(b);
  return Math.max(
    levenshteinRatio(ta.join(''), tb.join('')),
    levenshteinRatio(getLabCore(ta), getLabCore(tb))
  );
};

const getDuplicateReason = (report, { labName, testDate, fileName }) => {
  const newFile = normalizeFileName(fileName);
  const oldDate = String(report.report_date || '').slice(0, 10);
  const newDate = String(testDate || '').slice(0, 10);
  const datesDiffer = Boolean(oldDate && newDate && oldDate !== newDate);
  if (newFile && newFile === normalizeFileName(report.file_name) && !datesDiffer) return 'FILE_NAME';
  if (
    newDate &&
    newDate === oldDate &&
    getLabSimilarity(labName, report.source_name || report.lab_name) >= LAB_MATCH_THRESHOLD
  ) {
    return 'LAB_NAME';
  }
  return '';
};

const DUPLICATE_REASON_TEXT = {
  SAME_FILE: 'This exact file has already been uploaded.',
  FILE_NAME: 'A report with the same file name and test date already exists.',
  LAB_NAME: 'A report from a matching lab (80% or more) with the same test date already exists.',
};

const findDuplicateActiveReport = (
  allReports,
  allProfiles,
  { profileId, profileName, labName, testDate, fileName }
) => {
  const targetProfName = normalizeTextKey(profileName);
  return (
    allReports.find((r) => {
      if (r.deleted_at) return false;
      if (!getDuplicateReason(r, { labName, testDate, fileName })) return false;

      if (profileId && r.profile_id === profileId) return true;
      if (targetProfName) {
        const repProf = allProfiles.find((p) => p.profile_id === r.profile_id);
        if (repProf && normalizeTextKey(repProf.full_name) === targetProfName) return true;
      }
      return false;
    }) || null
  );
};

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

const normalizeObservationRecord = (obs, fallback = {}) => {
  if (!obs || typeof obs !== 'object') return null;
  const rawParameter = (obs.raw_parameter || obs.parameter || obs.parameter_name || obs.name || '').trim();
  const rawVal = obs.value ?? obs.value_numeric;
  const numericVal = rawVal !== null && rawVal !== undefined && rawVal !== '' ? Number(rawVal) : NaN;
  if (!rawParameter || Number.isNaN(numericVal)) return null;

  const { canonicalName, loincCode, canonicalKey } = canonicalizeBiomarker(
    rawParameter,
    obs.loinc_code || ''
  );

  const refLow = obs.ref_low != null && obs.ref_low !== '' ? Number(obs.ref_low) : null;
  const refHigh = obs.ref_high != null && obs.ref_high !== '' ? Number(obs.ref_high) : null;
  const rawDate = obs.report_date || obs.observed_at || obs.date || fallback.report_date || '';
  const reportDate = typeof rawDate === 'string' && rawDate.length >= 10 ? rawDate.slice(0, 10) : rawDate;

  return {
    ...obs,
    parameter: canonicalName,
    raw_parameter: rawParameter,
    canonical_key: canonicalKey,
    loinc_code: loincCode,
    value: numericVal,
    unit: (obs.unit || '').trim(),
    ref_low: Number.isNaN(refLow) ? null : refLow,
    ref_high: Number.isNaN(refHigh) ? null : refHigh,
    flag: obs.flag || evaluateFlag(numericVal, refLow, refHigh),
    report_id: obs.report_id || fallback.report_id || '',
    report_date: reportDate,
    source_type: obs.source_type || fallback.source_type || 'SCAN_UPLOAD',
    source_name: obs.source_name || obs.lab_name || fallback.source_name || 'Lab Report',
  };
};

const normalizeReportRecord = (rep) => {
  const sourceName = rep.source_name || rep.lab_name || rep.source_type || 'Lab Report';
  const rawDate = rep.report_date || '';
  const reportDate = typeof rawDate === 'string' && rawDate.length >= 10 ? rawDate.slice(0, 10) : rawDate;
  const uploadedAt = rep.uploaded_at || rep.created_at || '';
  const fallback = {
    report_id: rep.report_id,
    report_date: reportDate,
    source_type: rep.source_type || 'SCAN_UPLOAD',
    source_name: sourceName,
  };
  const observations = (rep.observations || [])
    .map((o) => normalizeObservationRecord(o, fallback))
    .filter(Boolean);

  return {
    ...rep,
    source_name: sourceName,
    report_date: reportDate,
    uploaded_at: uploadedAt,
    created_at: uploadedAt || rep.created_at || '',
    observations,
  };
};

const normalizeBackendAnalytics = (payload) => {
  if (!payload || typeof payload !== 'object') return null;
  const root = payload.analytics_report || payload.analytics || payload;
  const rawParams = root.parameters || root.trends || null;

  if (Array.isArray(rawParams) && rawParams.length > 0) {
    const dedupObsMap = new Map();

    for (const p of rawParams) {
      const paramName = (p.parameter || p.parameter_name || p.name || '').trim();
      if (!paramName) continue;
      const unit = (p.unit || '').trim();
      const refLow = p.ref_low != null && p.ref_low !== '' ? Number(p.ref_low) : null;
      const refHigh = p.ref_high != null && p.ref_high !== '' ? Number(p.ref_high) : null;

      const rawHistory = p.history || p.readings || p.points || p.data_points || [];
      let normalizedHistory = rawHistory
        .map((h) =>
          normalizeObservationRecord(
            {
              ...h,
              raw_parameter: h.raw_parameter || h.raw_label || h.parameter || h.parameter_name || paramName,
              parameter: paramName,
              loinc_code: h.loinc_code || p.loinc_code,
              unit: h.unit || unit,
              ref_low: h.ref_low ?? refLow,
              ref_high: h.ref_high ?? refHigh,
            },
            {
              report_date: p.latest_date || '',
              source_name: p.source_name || p.lab_name || 'Lab Report',
            }
          )
        )
        .filter(Boolean);

      if (
        normalizedHistory.length === 0 &&
        p.latest_value != null &&
        !Number.isNaN(Number(p.latest_value))
      ) {
        const single = normalizeObservationRecord({
          parameter: paramName,
          loinc_code: p.loinc_code,
          value: Number(p.latest_value),
          unit,
          ref_low: refLow,
          ref_high: refHigh,
          flag: p.latest_flag,
          report_id: p.report_id || `${paramName}-latest`,
          report_date: (p.latest_date || '').slice(0, 10),
          source_name: p.source_name || p.lab_name || 'Lab Report',
          source_type: p.source_type || 'SCAN_UPLOAD',
        });
        if (single) normalizedHistory = [single];
      }

      for (const obs of normalizedHistory) {
        const labNorm = normalizeTextKey(obs.source_name || obs.source_type || 'lab');
        const scopeKey =
          labNorm && obs.report_date
            ? `${labNorm}::${obs.report_date}`
            : `${obs.report_id || 'rpt'}::${obs.report_date}`;
        const obsKey = `${scopeKey}::${obs.canonical_key}`;
        dedupObsMap.set(obsKey, obs);
      }
    }

    const flatObservations = Array.from(dedupObsMap.values());
    const merged = buildLongitudinalAnalytics(flatObservations);
    return { ...merged, flatObservations };
  }

  const rawObs = root.observations || root.lab_observations || null;
  if (Array.isArray(rawObs) && rawObs.length > 0) {
    const flatObservations = rawObs.map((o) => normalizeObservationRecord(o)).filter(Boolean);
    const built = buildLongitudinalAnalytics(flatObservations);
    return { ...built, flatObservations };
  }

  return { parameters: [], persistentAlerts: [], flatObservations: [] };
};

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

    const repFallback = {
      report_id: rep.report_id,
      report_date: rep.report_date,
      source_type: rep.source_type,
      source_name: rep.source_name,
    };

    if (!bySourceDate.has(dedupKey)) {
      const obsMap = new Map();
      for (const rawObs of rep.observations || []) {
        const obs = normalizeObservationRecord(rawObs, repFallback);
        if (!obs) continue;
        const paramKey = obs.canonical_key || (obs.loinc_code || obs.parameter || '').toLowerCase().trim();
        if (!paramKey) continue;
        if (obsMap.has(paramKey)) duplicateObservationsSkipped += 1;
        obsMap.set(paramKey, obs);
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
      for (const rawObs of rep.observations || []) {
        const obs = normalizeObservationRecord(rawObs, repFallback);
        if (!obs) continue;
        const paramKey = obs.canonical_key || (obs.loinc_code || obs.parameter || '').toLowerCase().trim();
        if (!paramKey) continue;
        if (existing.obsMap.has(paramKey)) duplicateObservationsSkipped += 1;
        existing.obsMap.set(paramKey, obs);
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
  const byCanonical = new Map();
  for (const rawObs of flatObservations) {
    const obs = rawObs.canonical_key ? rawObs : normalizeObservationRecord(rawObs);
    if (!obs || !obs.parameter) continue;
    const key = obs.canonical_key || obs.parameter.toLowerCase();
    if (!byCanonical.has(key)) byCanonical.set(key, []);
    byCanonical.get(key).push(obs);
  }

  const parameters = [];
  const persistentAlerts = [];

  for (const [, list] of byCanonical.entries()) {
    const sorted = [...list].sort(
      (a, b) => new Date(a.report_date).getTime() - new Date(b.report_date).getTime()
    );
    const enriched = sorted.map((item) => ({
      ...item,
      value: Number(item.value),
      flag: item.flag || evaluateFlag(Number(item.value), item.ref_low, item.ref_high),
    }));

    const latest = enriched[enriched.length - 1];
    const paramName = latest.parameter;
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
    const totalOutOfRange = enriched.filter((e) => e.flag !== 'NORMAL').length;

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
      total_out_of_range: totalOutOfRange,
      history: enriched,
    });

    // Align with Doctor PDF: flag any biomarker with >= 2 out-of-range readings (consecutive OR intermittent)
    if (totalOutOfRange >= 2) {
      const specialist = SPECIALIST_MAP[paramName] || 'General Physician';
      const isPersistent = consecutiveAbnormal >= 2;
      persistentAlerts.push({
        parameter: paramName,
        consecutive_count: consecutiveAbnormal,
        total_out_of_range: totalOutOfRange,
        total_readings: enriched.length,
        is_persistent: isPersistent,
        latest_value: `${latest.value} ${latest.unit || ''}`,
        ref_range: `${latest.ref_low ?? '—'} – ${latest.ref_high ?? '—'} ${latest.unit || ''}`,
        flag: latest.flag,
        suggested_specialist: specialist,
        note: isPersistent
          ? `${paramName} has remained ${latest.flag.toLowerCase()} across ${consecutiveAbnormal} consecutive reports (${totalOutOfRange}/${enriched.length} total OOR, latest: ${latest.value} ${latest.unit || ''}). Consider consulting a ${specialist}.`
          : `${paramName} recorded ${totalOutOfRange} out-of-range readings across ${enriched.length} historical reports (latest: ${latest.value} ${latest.unit || ''}, ${latest.flag}). Consider consulting a ${specialist}.`,
      });
    }
  }

  parameters.sort((a, b) => {
    const score = (p) => (p.total_out_of_range >= 2 ? 0 : p.latest_flag !== 'NORMAL' ? 1 : 2);
    return score(a) - score(b) || a.parameter.localeCompare(b.parameter);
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
function TrendLineChart({ param, isDark = false }) {
  const isMobile = useIsMobile();
  const history = param.history || [];
  if (history.length === 0) return null;

  const width = isMobile ? 340 : 580;
  const height = isMobile ? 220 : 210;
  const padL = isMobile ? 34 : 48;
  const padR = isMobile ? 16 : 24;
  // On phones label only a few readings so dates and values do not collide
  const lastIdx = history.length - 1;
  const showLabel = (i) =>
    !isMobile || history.length <= 3 || i === 0 || i === lastIdx || i === Math.round(lastIdx / 2);
  const labelAnchor = (i) =>
    !isMobile || history.length === 1 ? 'middle' : i === 0 ? 'start' : i === lastIdx ? 'end' : 'middle';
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

  const bandFill = isDark ? '#064e3b' : '#dcfce7';
  const bandOpacity = isDark ? '0.55' : '0.65';
  const bandText = isDark ? '#6ee7b7' : '#15803d';
  const gridStroke = isDark ? '#334155' : '#e2e8f0';
  const axisText = isDark ? '#94a3b8' : '#64748b';
  const lineStroke = isDark ? '#60a5fa' : '#2563eb';
  const normalDot = isDark ? '#60a5fa' : '#2563eb';
  const abnormalDot = isDark ? '#f87171' : '#dc2626';
  const dotRing = isDark ? '#0f172a' : '#ffffff';
  const normalValTxt = isDark ? '#93c5fd' : '#1e3a8a';
  const abnormalValTxt = isDark ? '#fca5a5' : '#b91c1c';
  const dateTxt = isDark ? '#cbd5e1' : '#475569';
  const srcTxt = isDark ? '#64748b' : '#94a3b8';

  return (
    <div className="w-full overflow-x-auto">
      <svg viewBox={`0 0 ${width} ${height}`} className="w-full max-w-full h-auto sm:h-52 select-none">
        <rect
          x={padL}
          y={Math.min(refBandTop, refBandBottom)}
          width={width - padL - padR}
          height={Math.max(4, Math.abs(refBandBottom - refBandTop))}
          fill={bandFill}
          opacity={bandOpacity}
          rx="4"
        />
        <text
          x={width - padR - 4}
          y={Math.min(refBandTop, refBandBottom) + 12}
          textAnchor="end"
          fontSize="10"
          fill={bandText}
          fontWeight="600"
        >
          Allowable Range ({param.ref_low ?? '—'}–{param.ref_high ?? '—'} {param.unit})
        </text>

        {[minY, (minY + maxY) / 2, maxY].map((tick, idx) => (
          <g key={idx}>
            <line
              x1={padL}
              y1={mapY(tick)}
              x2={width - padR}
              y2={mapY(tick)}
              stroke={gridStroke}
              strokeDasharray="3 3"
            />
            <text x={padL - 8} y={mapY(tick) + 3} textAnchor="end" fontSize="10" fill={axisText}>
              {tick.toFixed(1)}
            </text>
          </g>
        ))}

        {history.length > 1 && (
          <polyline
            fill="none"
            stroke={lineStroke}
            strokeWidth="2.5"
            strokeLinecap="round"
            strokeLinejoin="round"
            points={pathPoints}
          />
        )}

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
                fill={abnormal ? abnormalDot : normalDot}
                stroke={dotRing}
                strokeWidth="2"
              />
              {showLabel(i) && (
                <>
              <text
                x={cx}
                y={cy - 10}
                textAnchor="middle"
                fontSize="11"
                fontWeight="700"
                fill={abnormal ? abnormalValTxt : normalValTxt}
              >
                {h.value}
              </text>
              <text x={cx} y={height - 14} textAnchor={labelAnchor(i)} fontSize="10" fill={dateTxt}>
                {formatShortDate(h.report_date)}
              </text>
              <text x={cx} y={height - 3} textAnchor={labelAnchor(i)} fontSize="9" fill={srcTxt}>
                {(h.source_name || '').slice(0, isMobile ? 12 : 14)}
              </text>
                </>
              )}
            </g>
          );
        })}
      </svg>
    </div>
  );
}

// ============================================================================
// ANIMATED ORGAN-LOOP UPLOAD BUSY OVERLAY (INLINE CLINICAL SVGS)
// ============================================================================
const ORGAN_UPLOAD_STEPS = [
  {
    id: 'heart',
    label: 'Heart',
    panel: 'Cardiovascular & Lipid Panel',
    accentBg: 'bg-rose-50 border-rose-200 text-rose-600',
    ringColor: 'border-t-rose-500',
    renderSvg: (cls) => (
      <svg viewBox="0 0 64 64" fill="none" className={cls} aria-hidden="true">
        <path
          d="M27 12v8m10-10v11m-17 0c-6.5 1.5-10 7.5-9.5 15.5C11.3 49 23.5 56 32 58c10-2 20.5-10.5 21-22.5.4-8.2-4.2-14.3-11-15.5-4.3-.8-7.4 1.3-9.5 3.6-1.8-2.2-5-4.2-12.5-2.6Z"
          stroke="currentColor"
          strokeWidth="3.2"
          strokeLinecap="round"
          strokeLinejoin="round"
          fill="currentColor"
          fillOpacity="0.14"
        />
        <path
          d="M24 35h5l3-7 4 13 3-6h5"
          stroke="currentColor"
          strokeWidth="2.8"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
    ),
  },
  {
    id: 'lungs',
    label: 'Lungs',
    panel: 'Hematology & Oxygenation (CBC)',
    accentBg: 'bg-sky-50 border-sky-200 text-sky-600',
    ringColor: 'border-t-sky-500',
    renderSvg: (cls) => (
      <svg viewBox="0 0 64 64" fill="none" className={cls} aria-hidden="true">
        <path d="M32 10v22m0-6-7 6m7-6 7 6" stroke="currentColor" strokeWidth="3.2" strokeLinecap="round" strokeLinejoin="round" />
        <path
          d="M25 22c-7.5 1-14 10-14 21 0 6.5 3.8 10 8.5 10 4 0 7.5-2.5 8.5-7V26c0-2.5-1.2-4.3-3-4Z"
          stroke="currentColor"
          strokeWidth="3"
          strokeLinejoin="round"
          fill="currentColor"
          fillOpacity="0.14"
        />
        <path
          d="M39 22c7.5 1 14 10 14 21 0 6.5-3.8 10-8.5 10-4 0-7.5-2.5-8.5-7V26c0-2.5 1.2-4.3 3-4Z"
          stroke="currentColor"
          strokeWidth="3"
          strokeLinejoin="round"
          fill="currentColor"
          fillOpacity="0.14"
        />
      </svg>
    ),
  },
  {
    id: 'liver',
    label: 'Liver',
    panel: 'Hepatic & Liver Function (LFT)',
    accentBg: 'bg-amber-50 border-amber-200 text-amber-600',
    ringColor: 'border-t-amber-500',
    renderSvg: (cls) => (
      <svg viewBox="0 0 64 64" fill="none" className={cls} aria-hidden="true">
        <path
          d="M11 32c0-10.5 9-17 22-17 10 0 20 3.2 20 9.5 0 4.5-4.5 7.5-10.5 8.8-5.2 1.1-9.5 3.6-12.5 8.2-3.2 4.8-7.5 7.5-12 7.5-4.5 0-7-4.5-7-17Z"
          stroke="currentColor"
          strokeWidth="3.2"
          strokeLinecap="round"
          strokeLinejoin="round"
          fill="currentColor"
          fillOpacity="0.14"
        />
        <path d="M31 15.5c-.5 7-2.5 12-7 16.5" stroke="currentColor" strokeWidth="2.6" strokeLinecap="round" />
      </svg>
    ),
  },
  {
    id: 'kidneys',
    label: 'Kidneys',
    panel: 'Renal Function & Electrolytes (KFT)',
    accentBg: 'bg-violet-50 border-violet-200 text-violet-600',
    ringColor: 'border-t-violet-500',
    renderSvg: (cls) => (
      <svg viewBox="0 0 64 64" fill="none" className={cls} aria-hidden="true">
        <path
          d="M23 16c-7.5 0-12 6.8-12 15.5S15.5 47 22.5 47c4.2 0 6.5-2.8 6.5-6.5 0-3-2-4.8-2-9s2-6 2-9c0-3.7-2.2-6.5-6-6.5Z"
          stroke="currentColor"
          strokeWidth="3"
          fill="currentColor"
          fillOpacity="0.14"
        />
        <path
          d="M41 16c7.5 0 12 6.8 12 15.5S48.5 47 41.5 47c-4.2 0-6.5-2.8-6.5-6.5 0-3 2-4.8 2-9s-2-6-2-9c0-3.7 2.2-6.5 6-6.5Z"
          stroke="currentColor"
          strokeWidth="3"
          fill="currentColor"
          fillOpacity="0.14"
        />
        <path d="M28 35c2 3 2.5 9 2.5 18M36 35c-2 3-2.5 9-2.5 18" stroke="currentColor" strokeWidth="2.8" strokeLinecap="round" />
      </svg>
    ),
  },
  {
    id: 'brain',
    label: 'Brain',
    panel: 'Vitamins (B12 / D) & Metabolic Health',
    accentBg: 'bg-emerald-50 border-emerald-200 text-emerald-600',
    ringColor: 'border-t-emerald-500',
    renderSvg: (cls) => (
      <svg viewBox="0 0 64 64" fill="none" className={cls} aria-hidden="true">
        <path
          d="M32 15c-4.5-3.2-12-1.8-14 4-5 1.5-7.5 7-5.5 12.2-3 4.2-1.5 11.2 4 13.3 1.5 5 8 7.5 13 4.5 1.1-.6 2-1.4 2.5-2.4V15Z"
          stroke="currentColor"
          strokeWidth="3"
          strokeLinejoin="round"
          fill="currentColor"
          fillOpacity="0.14"
        />
        <path
          d="M32 15c4.5-3.2 12-1.8 14 4 5 1.5 7.5 7 5.5 12.2 3 4.2 1.5 11.2-4 13.3-1.5 5-8 7.5-13 4.5-1.1-.6-2-1.4-2.5-2.4V15Z"
          stroke="currentColor"
          strokeWidth="3"
          strokeLinejoin="round"
          fill="currentColor"
          fillOpacity="0.14"
        />
        <path d="M22 28c2.5 0 4.5 1.8 4.5 4M42 28c-2.5 0-4.5 1.8-4.5 4M23 40c2.2 0 4-1.5 4.5-3.5M41 40c-2.2 0-4-1.5-4.5-3.5" stroke="currentColor" strokeWidth="2.4" strokeLinecap="round" />
      </svg>
    ),
  },
  {
    id: 'thyroid',
    label: 'Thyroid',
    panel: 'Endocrine & Glycemic Trends (TSH / HbA1c)',
    accentBg: 'bg-cyan-50 border-cyan-200 text-cyan-600',
    ringColor: 'border-t-cyan-500',
    renderSvg: (cls) => (
      <svg viewBox="0 0 64 64" fill="none" className={cls} aria-hidden="true">
        <path d="M32 10v44" stroke="currentColor" strokeWidth="2.8" strokeLinecap="round" strokeDasharray="3 4" />
        <path
          d="M28 31c-2-8-6-13-11-12-4.8 1-7.5 7.5-6.5 15.5 1 7.8 4.8 13 10 12.5 3.6-.3 6-4.2 7.5-9h8c1.5 4.8 3.9 8.7 7.5 9 5.2.5 9-4.7 10-12.5 1-8-1.7-14.5-6.5-15.5-5-1-9 4-11 12h-8Z"
          stroke="currentColor"
          strokeWidth="3"
          strokeLinejoin="round"
          fill="currentColor"
          fillOpacity="0.14"
        />
      </svg>
    ),
  },
];

function OrganUploadBusyOverlay({ visible, fileName, phaseLabel }) {
  const [organIdx, setOrganIdx] = useState(0);

  useEffect(() => {
    if (!visible) {
      setOrganIdx(0);
      return undefined;
    }
    const interval = setInterval(() => {
      setOrganIdx((prev) => (prev + 1) % ORGAN_UPLOAD_STEPS.length);
    }, 950);
    return () => clearInterval(interval);
  }, [visible]);

  if (!visible) return null;

  const current = ORGAN_UPLOAD_STEPS[organIdx];

  return (
    <div
      role="status"
      aria-live="polite"
      aria-busy="true"
      className="fixed inset-0 z-[55] bg-slate-950/65 backdrop-blur-sm flex items-center justify-center p-4"
    >
      <style>{`
        @keyframes medsaarOrganPop {
          0% { opacity: 0; transform: scale(0.82); }
          20% { opacity: 1; transform: scale(1.04); }
          50% { opacity: 1; transform: scale(1); }
          85% { opacity: 1; transform: scale(1.03); }
          100% { opacity: 0.9; transform: scale(0.98); }
        }
        @keyframes medsaarProgressSlide {
          0% { transform: translateX(-100%); }
          100% { transform: translateX(260%); }
        }
      `}</style>

      <div className="bg-white rounded-3xl max-w-md w-full shadow-2xl border border-slate-200 p-6 text-center space-y-5">
        <div className="inline-flex items-center gap-2 px-3 py-1 rounded-full bg-blue-50 border border-blue-200 text-blue-700 text-[11px] font-bold">
          <FileUp className="w-3.5 h-3.5 animate-bounce" />
          <span>{phaseLabel || 'Uploading & Analyzing Medical Report'}</span>
        </div>

        <div className="relative mx-auto w-32 h-32 flex items-center justify-center">
          <div
            className={`absolute inset-0 rounded-full border-4 border-slate-200 ${current.ringColor} animate-spin`}
            style={{ animationDuration: '1.15s' }}
          />
          <div
            className={`w-24 h-24 rounded-full border-2 flex items-center justify-center shadow-inner transition-colors duration-300 ${current.accentBg}`}
          >
            <div
              key={current.id}
              style={{ animation: 'medsaarOrganPop 0.95s ease-in-out' }}
              className="flex items-center justify-center"
            >
              {current.renderSvg('w-14 h-14')}
            </div>
          </div>
        </div>

        <div className="space-y-1">
          <h3 className="text-base font-bold text-slate-900">
            Scanning {current.label} Biomarkers...
          </h3>
          <p className="text-xs font-medium text-slate-600">{current.panel}</p>
          {fileName && (
            <p className="text-[11px] font-mono text-slate-400 truncate max-w-xs mx-auto pt-1">
              {fileName}
            </p>
          )}
        </div>

        <div className="grid grid-cols-6 gap-1.5 pt-1">
          {ORGAN_UPLOAD_STEPS.map((step, idx) => {
            const isActive = idx === organIdx;
            return (
              <div
                key={step.id}
                className={`flex flex-col items-center gap-1 p-1.5 rounded-xl border transition-all duration-300 ${
                  isActive
                    ? `${step.accentBg} scale-105 shadow-xs font-bold`
                    : 'bg-slate-50 border-slate-100 text-slate-400 opacity-65'
                }`}
              >
                {step.renderSvg('w-5 h-5')}
                <span className="text-[9px] leading-none truncate w-full text-center">
                  {step.label}
                </span>
              </div>
            );
          })}
        </div>

        <div className="space-y-1.5">
          <div className="w-full h-1.5 bg-slate-100 rounded-full overflow-hidden relative">
            <div
              className="absolute inset-y-0 left-0 w-2/5 rounded-full bg-gradient-to-r from-blue-500 via-emerald-500 to-blue-600"
              style={{ animation: 'medsaarProgressSlide 1.4s ease-in-out infinite' }}
            />
          </div>
          <p className="text-[11px] text-slate-500 flex items-center justify-center gap-1.5">
            <ShieldCheck className="w-3.5 h-3.5 text-emerald-600 shrink-0" />
            <span>Zero-PII encrypted upload • Main dashboard will activate automatically</span>
          </p>
        </div>
      </div>
    </div>
  );
}

// ============================================================================
// MAIN APPLICATION
// ============================================================================
export default function App() {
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
  const [demoGateOpen, setDemoGateOpen] = useState(false);
  const [demoPassword, setDemoPassword] = useState('');

  const recaptchaContainerRef = useRef(null);
  const recaptchaVerifierRef = useRef(null);
  const firebaseConfirmRef = useRef(null);

  const profileSaveLockRef = useRef(false);
  const hitlLockRef = useRef(false);
  const fileInputRef = useRef(null);
  const paramDetailRef = useRef(null);

  const [profiles, setProfiles] = useState(DEFAULT_MODE === 'LIVE' ? [] : SEED_PROFILES);
  const [reports, setReports] = useState(DEFAULT_MODE === 'LIVE' ? [] : SEED_REPORTS);
  const [liveAnalyticsByProfile, setLiveAnalyticsByProfile] = useState({});
  const [selectedProfileId, setSelectedProfileId] = useState(
    DEFAULT_MODE === 'LIVE' ? null : SEED_PROFILES[0].profile_id
  );
  const [loadingReports, setLoadingReports] = useState(false);

  const [activeTab, setActiveTab] = useState('ANALYTICS');
  const [selectedParamName, setSelectedParamName] = useState('HbA1c');
  const [showDeletedReports, setShowDeletedReports] = useState(true);
  const [reportSearch, setReportSearch] = useState('');
  const [reportAbnormalOnly, setReportAbnormalOnly] = useState(false);
  const [expandedReportIds, setExpandedReportIds] = useState({});
  const [toast, setToast] = useState(null);

  const [profileModal, setProfileModal] = useState(null);
  const [profileSaving, setProfileSaving] = useState(false);
  const [profileModalError, setProfileModalError] = useState('');
  const [confirmModal, setConfirmModal] = useState(null);
  const [hitlModal, setHitlModal] = useState(null);

  const [uploadSourceType, setUploadSourceType] = useState('SCAN_UPLOAD');
  const [uploadSourceName, setUploadSourceName] = useState(
    DEFAULT_MODE === 'LIVE' ? '' : 'Dr. Lal PathLabs'
  );
  const [uploadReportDate, setUploadReportDate] = useState(
    DEFAULT_MODE === 'LIVE' ? '' : getTodayYmd()
  );
  const [uploadPatientName, setUploadPatientName] = useState('Rajesh K. Sharma');
  const [uploadPatientAge, setUploadPatientAge] = useState('48');
  const [uploadPatientGender, setUploadPatientGender] = useState('female');
  const [uploadFile, setUploadFile] = useState(null);
  const [uploadFileName, setUploadFileName] = useState('');
  const [uploadBusy, setUploadBusy] = useState(false);
  const [hitlSubmitting, setHitlSubmitting] = useState(false);
  const [uploadBanner, setUploadBanner] = useState(null);

  const [abdmMode, setAbdmMode] = useState(DEFAULT_MODE === 'LIVE' ? 'LIVE_V3' : 'SANDBOX');
  const [abdmBusy, setAbdmBusy] = useState(false);
  const [abdmCheckingConsent, setAbdmCheckingConsent] = useState(false);
  const [abdmResult, setAbdmResult] = useState(null);
  const [abdmConsentState, setAbdmConsentState] = useState(null);

  // User Display Preferences (Theme, Font Style/Size, Language) — Saved Per Profile
  const [uiPrefs, setUiPrefs] = useState(() => loadLocalUiPrefs(null));
  const [settingsModalOpen, setSettingsModalOpen] = useState(false);
  const [settingsDraft, setSettingsDraft] = useState(() => loadLocalUiPrefs(null));
  const [savingPrefs, setSavingPrefs] = useState(false);
  const [duplicateAlert, setDuplicateAlert] = useState(null);

  const showToast = useCallback((message, tone = 'info') => {
    setToast({ message, tone });
    setTimeout(() => setToast(null), 5000);
  }, []);

  useEffect(() => {
    if (mode === 'LIVE') {
      setAbdmMode('LIVE_V3');
    }
  }, [mode]);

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

  const fetchLiveReportsForProfile = useCallback(
    async (profileId, overrideToken = null) => {
      const authToken = overrideToken || token;
      if (mode !== 'LIVE' || !authToken || !profileId) return;
      setLoadingReports(true);
      try {
        const [repRes, anaRes] = await Promise.all([
          fetch(`${API_BASE}/v1/profiles/${profileId}/reports?include_deleted=true`, {
            headers: { Authorization: `Bearer ${authToken}` },
            cache: 'no-store',
          }),
          fetch(`${API_BASE}/v1/profiles/${profileId}/analytics`, {
            headers: { Authorization: `Bearer ${authToken}` },
            cache: 'no-store',
          }).catch(() => null),
        ]);

        let fetchedReports = [];
        if (repRes.ok) {
          const data = await repRes.json().catch(() => ({}));
          fetchedReports = (data.reports || []).map((r) => normalizeReportRecord(r));
        } else if (repRes.status !== 404) {
          const errBody = await repRes.json().catch(() => ({}));
          throw new Error(errBody.detail || `HTTP ${repRes.status}`);
        }

        let parsedAnalytics = null;
        if (anaRes && anaRes.ok) {
          const anaData = await anaRes.json().catch(() => null);
          parsedAnalytics = normalizeBackendAnalytics(anaData);
        }

        if (parsedAnalytics && parsedAnalytics.flatObservations.length > 0) {
          const obsByReportId = new Map();
          const obsByDate = new Map();
          for (const obs of parsedAnalytics.flatObservations) {
            if (obs.report_id) {
              if (!obsByReportId.has(obs.report_id)) obsByReportId.set(obs.report_id, []);
              obsByReportId.get(obs.report_id).push(obs);
            }
            if (obs.report_date) {
              if (!obsByDate.has(obs.report_date)) obsByDate.set(obs.report_date, []);
              obsByDate.get(obs.report_date).push(obs);
            }
          }
          fetchedReports = fetchedReports.map((rep) => {
            if (rep.observations && rep.observations.length > 0) return rep;
            const matched =
              obsByReportId.get(rep.report_id) ||
              (!rep.deleted_at && obsByDate.get(rep.report_date)) ||
              [];
            return { ...rep, observations: matched };
          });
        }

        setReports((prev) => [
          ...prev.filter((r) => r.profile_id !== profileId),
          ...fetchedReports,
        ]);

        if (parsedAnalytics) {
          setLiveAnalyticsByProfile((prev) => ({
            ...prev,
            [profileId]: {
              parameters: parsedAnalytics.parameters,
              persistentAlerts: parsedAnalytics.persistentAlerts,
            },
          }));
        }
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

  // Sync UI preferences whenever the active selected profile changes
  useEffect(() => {
    if (!selectedProfile) {
      setUiPrefs(loadLocalUiPrefs(null));
      return;
    }
    if (
      selectedProfile.ui_preferences &&
      typeof selectedProfile.ui_preferences === 'object' &&
      Object.keys(selectedProfile.ui_preferences).length > 0
    ) {
      const merged = sanitizeUiPrefs(selectedProfile.ui_preferences);
      setUiPrefs(merged);
      saveLocalUiPrefs(selectedProfile.profile_id, merged);
    } else {
      setUiPrefs(loadLocalUiPrefs(selectedProfile.profile_id));
    }
  }, [selectedProfile]);

  const isDark = uiPrefs.theme === 'dark';

  const t = useCallback(
    (key) => {
      const dict = I18N_STRINGS[uiPrefs.language] || I18N_STRINGS.en;
      return dict[key] || I18N_STRINGS.en[key] || key;
    },
    [uiPrefs.language]
  );

  const persistUiPreferences = useCallback(
    async (rawNextPrefs, showFeedback = true) => {
      const clean = sanitizeUiPrefs(rawNextPrefs);
      const targetPid =
        selectedProfile && !selectedProfile.deleted_at ? selectedProfile.profile_id : null;

      setUiPrefs(clean);
      saveLocalUiPrefs(targetPid, clean);

      if (targetPid) {
        setProfiles((prev) =>
          prev.map((p) =>
            p.profile_id === targetPid ? { ...p, ui_preferences: clean } : p
          )
        );
      }

      if (mode === 'LIVE' && token && targetPid) {
        setSavingPrefs(true);
        try {
          const res = await fetch(`${API_BASE}/v1/profiles/${targetPid}`, {
            method: 'PATCH',
            headers: {
              'Content-Type': 'application/json',
              Authorization: `Bearer ${token}`,
            },
            body: JSON.stringify({ ui_preferences: clean }),
          });
          if (!res.ok && res.status !== 404 && res.status !== 405) {
            const errBody = await res.json().catch(() => ({}));
            throw new Error(errBody.detail || `HTTP ${res.status}`);
          }
          if (showFeedback) {
            showToast(
              `Preferences saved to ${selectedProfile.full_name}'s profile.`,
              'success'
            );
          }
        } catch (err) {
          showToast(
            `Applied locally, but could not sync preferences to cloud: ${err.message}`,
            'warning'
          );
        } finally {
          setSavingPrefs(false);
        }
      } else if (showFeedback) {
        showToast(
          targetPid
            ? `Preferences saved for ${selectedProfile.full_name}.`
            : 'Preferences updated for this session.',
          'success'
        );
      }
    },
    [mode, token, selectedProfile, showToast]
  );

  const handleQuickToggleTheme = () => {
    const nextTheme = isDark ? 'light' : 'dark';
    persistUiPreferences({ ...uiPrefs, theme: nextTheme }, false);
  };

  const openSettingsModal = () => {
    setSettingsDraft(sanitizeUiPrefs(uiPrefs));
    setSettingsModalOpen(true);
  };

  const handleSaveSettingsModal = async (e) => {
    e.preventDefault();
    await persistUiPreferences(settingsDraft, true);
    setSettingsModalOpen(false);
  };

  // Dynamically sync Browser Tab Title & Meta Description for real clinical clarity
  useEffect(() => {
    if (typeof document === 'undefined') return;

    let pageTitle = APP_BRAND_TITLE;
    if (token) {
      if (!selectedProfile) {
        pageTitle = 'MedSaar — Upload First Lab Report & Create Profile';
      } else {
        const tabLabel =
          activeTab === 'ANALYTICS'
            ? 'Longitudinal Trends'
            : activeTab === 'REPORTS'
            ? 'Reports Vault'
            : 'Upload & ABHA Pull';
        pageTitle = `${selectedProfile.full_name} • ${tabLabel} | MedSaar`;
      }
    }
    document.title = pageTitle;

    let metaDesc = document.querySelector('meta[name="description"]');
    if (!metaDesc) {
      metaDesc = document.createElement('meta');
      metaDesc.setAttribute('name', 'description');
      document.head.appendChild(metaDesc);
    }
    metaDesc.setAttribute('content', APP_META_DESCRIPTION);
  }, [token, selectedProfile, activeTab]);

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

  const analytics = useMemo(() => {
    if (!selectedProfile || selectedProfile.deleted_at) {
      return { parameters: [], persistentAlerts: [] };
    }
    const localAnalytics = buildLongitudinalAnalytics(dedupSummary.flatObservations);
    if (localAnalytics.parameters.length > 0) {
      return localAnalytics;
    }
    if (mode === 'LIVE' && liveAnalyticsByProfile[selectedProfile.profile_id]) {
      return liveAnalyticsByProfile[selectedProfile.profile_id];
    }
    return localAnalytics;
  }, [dedupSummary.flatObservations, mode, selectedProfile, liveAnalyticsByProfile]);

  const activeParam = useMemo(() => {
    if (!analytics.parameters.length) return null;
    return (
      analytics.parameters.find((p) => p.parameter === selectedParamName) ||
      analytics.parameters[0]
    );
  }, [analytics.parameters, selectedParamName]);

  const hitlDuplicateReport = useMemo(() => {
    if (!hitlModal) return null;
    const labName = hitlModal.extractedLabName || '';
    const testDate = hitlModal.extractedReportDate || '';
    const fileName = uploadFileName;
    if (!fileName && (!labName || !testDate)) return null;

    if (hitlModal.actionMode === 'CREATE_NEW') {
      const targetName = hitlModal.newProfileData?.full_name || hitlModal.extractedName || '';
      return findDuplicateActiveReport(reports, profiles, {
        profileId: null,
        profileName: targetName,
        labName,
        testDate,
        fileName,
      });
    }

    const chosenProf = profiles.find((p) => p.profile_id === hitlModal.chosenProfileId);
    return findDuplicateActiveReport(reports, profiles, {
      profileId: hitlModal.chosenProfileId,
      profileName: chosenProf?.full_name || '',
      labName,
      testDate,
      fileName,
    });
  }, [hitlModal, reports, profiles, uploadFileName]);

  const showDuplicatePopup = (existing, { profileName, reason, fileName }) => {
    setDuplicateAlert({
      reason: DUPLICATE_REASON_TEXT[reason] || DUPLICATE_REASON_TEXT.LAB_NAME,
      fileName,
      profileName,
      sourceName: existing.source_name,
      reportDate: existing.report_date,
      uploadedAt: existing.uploaded_at || existing.created_at,
      reportId: existing.report_id,
    });
  };

  // Pop up as soon as the confirmation screen detects a duplicate
  useEffect(() => {
    if (!hitlModal || !hitlDuplicateReport) return;
    showDuplicatePopup(hitlDuplicateReport, {
      profileName: profiles.find((p) => p.profile_id === hitlDuplicateReport.profile_id)?.full_name,
      reason: getDuplicateReason(hitlDuplicateReport, {
        labName: hitlModal.extractedLabName,
        testDate: hitlModal.extractedReportDate,
        fileName: uploadFileName,
      }),
      fileName: uploadFileName,
    });
  }, [hitlDuplicateReport?.report_id]);

  // ============================================================================
  // AUTH HANDLERS (FIREBASE PHONE AUTH IN LIVE MODE + DEMO MODE FALLBACK)
  // ============================================================================
  // Single place for switching between Live API and Interactive Demo
  const switchMode = (next) => {
    const isLive = next === 'LIVE';
    resetRecaptcha();
    firebaseConfirmRef.current = null;
    setMode(next);
    setOtpSent(false);
    setAuthError('');
    setDevOtpHint('');
    setOtpNotice('');
    setResendCooldown(0);
    setOtp(isLive ? '' : '123456');
    setUploadSourceName(isLive ? '' : 'Dr. Lal PathLabs');
    setUploadReportDate(isLive ? '' : getTodayYmd());
    setAbdmMode(isLive ? 'LIVE_V3' : 'SANDBOX');
    // Never carry demo records into a live session (or the reverse)
    setProfiles(isLive ? [] : SEED_PROFILES);
    setReports(isLive ? [] : SEED_REPORTS);
    setSelectedProfileId(isLive ? null : SEED_PROFILES[0].profile_id);
    setLiveAnalyticsByProfile({});
  };

  const closeDemoGate = () => {
    setDemoGateOpen(false);
    setDemoPassword('');
  };

  const handleModeButtonClick = () => {
    if (mode === 'DEMO') {
      switchMode('LIVE');
      return;
    }
    setAuthError('');
    setDemoPassword('');
    setDemoGateOpen(true);
  };

  const handleDemoPasswordSubmit = (e) => {
    e.preventDefault();
    const isCorrect = demoPassword === getDemoAdminPassword();
    closeDemoGate();
    if (isCorrect) {
      switchMode('DEMO');
    } else {
      setAuthError('Incorrect admin password. You are still in Live API mode.');
    }
  };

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
        const rawMsg = err?.message || '';
        if (code === 'auth/too-many-requests') {
          setAuthError('Too many SMS requests for this number. Please wait a few minutes and try again.');
        } else if (code === 'auth/operation-not-allowed') {
          if (/region|sms/i.test(rawMsg)) {
            setAuthError(
              'SMS to India (+91) is blocked by Firebase SMS region policy. Go to Firebase Console -> Authentication -> Settings -> SMS region policy -> select Allow -> add India (+91) -> Save.'
            );
          } else {
            setAuthError(
              `Firebase blocked Phone Auth (${rawMsg || code}). Verify BOTH: (1) Authentication -> Sign-in method -> Phone is Enabled, and (2) Authentication -> Settings -> SMS region policy allows India (+91).`
            );
          }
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
        const userCredential = await firebaseConfirmRef.current.confirm(otp.trim());
        const firebaseIdToken = await userCredential.user.getIdToken(true);

        const res = await fetch(`${API_BASE}/v1/auth/firebase-login`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ id_token: firebaseIdToken }),
        });
        const rawText = await res.text();
        let data = {};
        try {
          data = rawText ? JSON.parse(rawText) : {};
        } catch {
          data = {};
        }
        if (!res.ok) {
          const fallbackMsg =
            rawText && !rawText.trim().startsWith('<')
              ? rawText.slice(0, 180)
              : `Unexpected HTTP ${res.status} response from ${API_BASE}/v1/auth/firebase-login`;
          throw new Error(
            `Backend verification of Firebase login failed (HTTP ${res.status}): ${
              data.detail || fallbackMsg
            }`
          );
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

  const handleLogout = async () => {
    try {
      if (typeof window !== 'undefined' && window.firebase?.auth) {
        await window.firebase.auth().signOut();
      }
    } catch {
      // Ignore Firebase sign-out cleanup errors
    }
    resetRecaptcha();
    firebaseConfirmRef.current = null;
    setToken(null);
    setOtpSent(false);
    setOtp(mode === 'LIVE' ? '' : '123456');
    setAuthError('');
    setOtpNotice('');
    setDevOtpHint('');
    setResendCooldown(0);
    setUploadBanner(null);
    setAbdmResult(null);
    setAbdmConsentState(null);
    setHitlModal(null);
    setProfileModal(null);
    setConfirmModal(null);
    if (mode === 'DEMO') switchMode('LIVE');
  };

  // ============================================================================
  // PROFILE CRUD & 30-DAY SOFT-DELETE / RESTORE HANDLERS
  // ============================================================================
  const openCreateProfileModal = (isMandatory = false) => {
    setProfileModalError('');
    setProfileModal({
      mode: 'CREATE',
      isMandatory,
      data: {
        full_name: '',
        age: '',
        gender: 'male',
        abha_address: '',
        relationship: activeProfiles.length === 0 ? 'main' : '',
        parental_consent: false,
      },
    });
  };

  const openEditProfileModal = (prof) => {
    setProfileModalError('');
    setProfileModal({
      mode: 'EDIT',
      isMandatory: false,
      profileId: prof.profile_id,
      data: {
        full_name: prof.full_name || '',
        age: prof.age != null ? String(prof.age) : '',
        gender: prof.gender || 'other',
        abha_address: prof.abha_address || '',
        relationship: getRelationship(prof, activeProfiles),
        parental_consent: Boolean(prof.parental_consent),
      },
    });
  };

  const handleSaveProfile = async (e) => {
    e.preventDefault();
    if (!profileModal || profileSaveLockRef.current || profileSaving) return;

    const { full_name, age, gender, abha_address, parental_consent } = profileModal.data;
    const cleanName = (full_name || '').trim();
    const numericAge = Number(age);

    if (!cleanName) {
      setProfileModalError('Enter a valid patient full name.');
      return;
    }
    if (age === '' || Number.isNaN(numericAge) || numericAge < 0 || numericAge > 120) {
      setProfileModalError('Enter a valid age between 0 and 120.');
      return;
    }
    if (numericAge < 18 && !parental_consent) {
      setProfileModalError(
        'DPDP Rules 2025: Verifiable parental/guardian consent is required for profiles under 18.'
      );
      return;
    }

    // openCreateProfileModal can run before the profile list has refreshed
    const relationship =
      activeProfiles.length === 0 ? 'main' : profileModal.data.relationship || '';
    const relationshipError = getRelationshipError(
      { relationship, gender, age: numericAge },
      activeProfiles,
      profileModal.profileId || null
    );
    if (relationshipError) {
      setProfileModalError(relationshipError);
      return;
    }

    profileSaveLockRef.current = true;
    setProfileSaving(true);
    setProfileModalError('');

    try {
      if (profileModal.mode === 'CREATE') {
        let createdId = `PRF-${Math.random().toString(16).slice(2, 10).toUpperCase()}`;
        if (mode === 'LIVE') {
          const res = await fetch(`${API_BASE}/v1/profiles`, {
            method: 'POST',
            headers: {
              'Content-Type': 'application/json',
              Authorization: `Bearer ${token}`,
            },
            body: JSON.stringify({
              full_name: cleanName,
              age: numericAge,
              gender: gender || 'other',
              abha_address: (abha_address || '').trim() || null,
              relationship,
              parental_consent_verified: Boolean(parental_consent),
              ui_preferences: sanitizeUiPrefs(uiPrefs),
            }),
          });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) {
            throw new Error(data.detail || `Failed to create profile (HTTP ${res.status}).`);
          }
          createdId = data.profile_id || createdId;
        }

        const newProf = {
          profile_id: createdId,
          full_name: cleanName,
          age: numericAge,
          gender: gender || 'other',
          abha_address: (abha_address || '').trim(),
          relationship,
          is_default: relationship === 'main',
          is_minor: numericAge < 18,
          parental_consent: Boolean(parental_consent),
          ui_preferences: sanitizeUiPrefs(uiPrefs),
          deleted_at: null,
          purge_after: null,
        };
        setProfiles((prev) =>
          prev.some((p) => p.profile_id === createdId) ? prev : [...prev, newProf]
        );
        setSelectedProfileId(createdId);
        setProfileModal(null);
        showToast(`Created profile ${createdId} (${cleanName}).`, 'success');
      } else {
        const targetId = profileModal.profileId;
        if (mode === 'LIVE') {
          const res = await fetch(`${API_BASE}/v1/profiles/${targetId}`, {
            method: 'PATCH',
            headers: {
              'Content-Type': 'application/json',
              Authorization: `Bearer ${token}`,
            },
            body: JSON.stringify({
              full_name: cleanName,
              age: numericAge,
              gender: gender || 'other',
              abha_address: (abha_address || '').trim() || null,
              relationship,
              parental_consent_verified: Boolean(parental_consent),
            }),
          });
          if (!res.ok && res.status !== 404 && res.status !== 405) {
            const data = await res.json().catch(() => ({}));
            throw new Error(data.detail || `Failed to update profile (HTTP ${res.status}).`);
          }
        }

        setProfiles((prev) =>
          prev.map((p) =>
            p.profile_id === targetId
              ? {
                  ...p,
                  full_name: cleanName,
                  age: numericAge,
                  gender: gender || 'other',
                  abha_address: (abha_address || '').trim(),
                  relationship,
                  is_default: relationship === 'main',
                  is_minor: numericAge < 18,
                  parental_consent: Boolean(parental_consent),
                }
              : p
          )
        );
        setProfileModal(null);
        showToast(`Updated profile details for ${cleanName}.`, 'success');
      }
    } catch (err) {
      const msg = err?.message || 'Could not save profile.';
      setProfileModalError(msg);
      showToast(msg, 'error');
    } finally {
      profileSaveLockRef.current = false;
      setProfileSaving(false);
    }
  };

  const executeConfirmedDelete = async () => {
    if (!confirmModal) return;
    const { type, target } = confirmModal;
    const nowIso = new Date().toISOString();
    const purgeIso = addDaysIso(new Date(), SOFT_DELETE_DAYS);

    try {
      if (type === 'PROFILE') {
        if (mode === 'LIVE') {
          const res = await fetch(`${API_BASE}/v1/profiles/${target.profile_id}`, {
            method: 'DELETE',
            headers: { Authorization: `Bearer ${token}` },
          });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) {
            throw new Error(data.detail || `Failed to delete profile (HTTP ${res.status}).`);
          }
        }
        setProfiles((prev) =>
          prev.map((p) =>
            p.profile_id === target.profile_id
              ? { ...p, deleted_at: nowIso, purge_after: purgeIso }
              : p
          )
        );
        setReports((prev) =>
          prev.map((r) =>
            r.profile_id === target.profile_id && !r.deleted_at
              ? { ...r, deleted_at: nowIso, purge_after: purgeIso, deleted_with_profile: true }
              : r
          )
        );
        showToast(
          `Soft-deleted profile ${target.full_name}. Restorable for ${SOFT_DELETE_DAYS} days.`,
          'warning'
        );
      } else {
        if (mode === 'LIVE') {
          const res = await fetch(`${API_BASE}/v1/reports/${target.report_id}`, {
            method: 'DELETE',
            headers: { Authorization: `Bearer ${token}` },
          });
          const data = await res.json().catch(() => ({}));
          if (!res.ok) {
            throw new Error(data.detail || `Failed to delete report (HTTP ${res.status}).`);
          }
        }
        setReports((prev) =>
          prev.map((r) =>
            r.report_id === target.report_id
              ? { ...r, deleted_at: nowIso, purge_after: purgeIso, deleted_with_profile: false }
              : r
          )
        );
        if (mode === 'LIVE' && selectedProfile?.profile_id) {
          await fetchLiveReportsForProfile(selectedProfile.profile_id);
        }
        showToast(
          `Soft-deleted report ${target.source_name} (${formatShortDate(
            target.report_date
          )}). Restorable for ${SOFT_DELETE_DAYS} days.`,
          'warning'
        );
      }
      setConfirmModal(null);
    } catch (err) {
      showToast(err?.message || 'Delete operation failed.', 'error');
    }
  };

  const handleRestoreProfile = async (profileId) => {
    try {
      if (mode === 'LIVE') {
        const res = await fetch(`${API_BASE}/v1/profiles/${profileId}/restore`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}` },
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(data.detail || `Failed to restore profile (HTTP ${res.status}).`);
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
      if (mode === 'LIVE') {
        await fetchLiveReportsForProfile(profileId);
      }
      showToast('Profile and linked reports restored.', 'success');
    } catch (err) {
      showToast(err?.message || 'Could not restore profile.', 'error');
    }
  };

  const handleRestoreReport = async (rep) => {
    const dupActive = findDuplicateActiveReport(reports, profiles, {
      profileId: rep.profile_id,
      profileName: selectedProfile?.full_name || '',
      labName: rep.source_name,
      testDate: rep.report_date,
      fileName: rep.file_name,
    });
    if (dupActive) {
      showDuplicatePopup(dupActive, {
        profileName: selectedProfile?.full_name,
        reason: getDuplicateReason(dupActive, {
          labName: rep.source_name,
          testDate: rep.report_date,
          fileName: rep.file_name,
        }),
        fileName: rep.file_name,
      });
      return;
    }

    try {
      if (mode === 'LIVE') {
        const res = await fetch(`${API_BASE}/v1/reports/${rep.report_id}/restore`, {
          method: 'POST',
          headers: { Authorization: `Bearer ${token}` },
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(data.detail || `Failed to restore report (HTTP ${res.status}).`);
        }
      }
      setReports((prev) =>
        prev.map((r) =>
          r.report_id === rep.report_id
            ? { ...r, deleted_at: null, purge_after: null, deleted_with_profile: false }
            : r
        )
      );
      if (mode === 'LIVE' && selectedProfile?.profile_id) {
        await fetchLiveReportsForProfile(selectedProfile.profile_id);
      }
      showToast(`Restored report ${rep.source_name} (${formatShortDate(rep.report_date)}).`, 'success');
    } catch (err) {
      showToast(err?.message || 'Could not restore report.', 'error');
    }
  };

  // ============================================================================
  // INGESTION WITH 0-PROFILE DIRECT UPLOAD, DEDUPLICATION & 75% HITL GATE
  // ============================================================================
  const ingestReportWithDedup = (targetProfileId, incomingReport) => {
    const targetProf = profiles.find((p) => p.profile_id === targetProfileId);
    const incomingKey = buildSourceDateDedupKey(
      targetProfileId,
      incomingReport.source_type,
      incomingReport.source_name,
      incomingReport.report_date
    );

    const existingActive = findDuplicateActiveReport(reports, profiles, {
      profileId: targetProfileId,
      profileName: targetProf?.full_name || '',
      labName: incomingReport.source_name,
      testDate: incomingReport.report_date,
      fileName: incomingReport.file_name,
    });

    if (existingActive) {
      showDuplicatePopup(existingActive, {
        profileName: targetProf?.full_name,
        reason: getDuplicateReason(existingActive, {
          labName: incomingReport.source_name,
          testDate: incomingReport.report_date,
          fileName: incomingReport.file_name,
        }),
        fileName: incomingReport.file_name,
      });
      return {
        deduplicated: true,
        blockedDuplicate: true,
        reportId: existingActive.report_id,
        uploadedAt: existingActive.uploaded_at || existingActive.created_at,
        addedCount: 0,
        skippedCount: (incomingReport.observations || []).length,
        dedupKey: incomingKey,
      };
    }

    const nowIso = new Date().toISOString();
    const finalReport = {
      ...incomingReport,
      profile_id: targetProfileId,
      uploaded_at: nowIso,
      created_at: nowIso,
      deleted_at: null,
      purge_after: null,
      deleted_with_profile: false,
    };
    setReports((prev) => [finalReport, ...prev]);
    return {
      deduplicated: false,
      blockedDuplicate: false,
      reportId: finalReport.report_id,
      uploadedAt: nowIso,
      addedCount: finalReport.observations.length,
      skippedCount: 0,
      dedupKey: incomingKey,
    };
  };

  const handleUploadSubmit = async (e) => {
    e.preventDefault();
    const hasActiveProfiles = activeProfiles.length > 0;

    // Pre-upload duplicate guard when Profile + Lab Name + Test Date are already known
    if (
      hasActiveProfiles &&
      selectedProfile &&
      !selectedProfile.deleted_at &&
      uploadReportDate
    ) {
      const preDup = findDuplicateActiveReport(reports, profiles, {
        profileId: selectedProfile.profile_id,
        profileName: selectedProfile.full_name,
        labName: uploadSourceName.trim(),
        testDate: uploadReportDate,
        fileName: uploadFileName,
      });
      if (preDup) {
        setUploadBanner({
          blockedDuplicate: true,
          deduplicated: true,
          reportId: preDup.report_id,
          profileName: selectedProfile.full_name,
          sourceName: preDup.source_name,
          reportDate: preDup.report_date,
          uploadedAt: preDup.uploaded_at || preDup.created_at,
          addedCount: 0,
          skippedCount: (preDup.observations || []).length,
        });
        showDuplicatePopup(preDup, {
          profileName: selectedProfile.full_name,
          reason: getDuplicateReason(preDup, {
            labName: uploadSourceName.trim(),
            testDate: uploadReportDate,
            fileName: uploadFileName,
          }),
          fileName: uploadFileName,
        });
        return;
      }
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
        if (selectedProfile?.profile_id && !selectedProfile.deleted_at) {
          formData.append('target_profile_id', selectedProfile.profile_id);
        }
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
        const rawText = await res.text();
        let data = {};
        try {
          data = rawText ? JSON.parse(rawText) : {};
        } catch {
          data = {};
        }
        if (!res.ok) {
          const fallbackMsg =
            rawText && !rawText.trim().startsWith('<')
              ? rawText.slice(0, 180)
              : `HTTP ${res.status} from /api/v1/reports/upload`;
          throw new Error(data.detail || `Upload failed on backend (HTTP ${res.status}): ${fallbackMsg}`);
        }

        if (data.status === 'AWAITING_PROFILE_CONFIRM') {
          const extDetails = data.extracted_patient_details || {};
          const extractedName = (
            data.extracted_name_on_report ||
            data.extracted_patient_name ||
            extDetails.full_name ||
            data.suggested_new_profile?.full_name ||
            ''
          ).trim();
          const extractedAge =
            data.extracted_patient_age ??
            data.extracted_age ??
            data.extracted_age_on_report ??
            extDetails.age ??
            data.suggested_new_profile?.age ??
            '';
          const rawGender = (
            data.extracted_patient_gender ||
            data.extracted_gender ||
            data.extracted_gender_on_report ||
            extDetails.gender ||
            data.suggested_new_profile?.gender ||
            'other'
          ).toLowerCase();
          const extractedGender = ['male', 'female', 'other'].includes(rawGender)
            ? rawGender
            : 'other';
          const extractedLabName = (
            data.extracted_lab_name ||
            data.lab_name ||
            data.source_name ||
            uploadSourceName ||
            ''
          ).trim();
          const extractedReportDate = (
            data.extracted_report_date ||
            data.report_date ||
            uploadReportDate ||
            ''
          ).slice(0, 10);

          const isFirstProfile = !hasActiveProfiles || data.reason === 'NO_EXISTING_PROFILES';
          const targetId =
            data.target_profile_id || selectedProfile?.profile_id || activeProfiles[0]?.profile_id || null;
          const targetProf = activeProfiles.find((p) => p.profile_id === targetId) || activeProfiles[0] || null;

          const backendCandidates = (data.all_profiles || data.suggested_profiles || []).map((sp) => ({
            profile_id: sp.profile_id,
            full_name: sp.display_name || sp.full_name || sp.profile_id,
            score: Number(sp.similarity_score ?? data.best_similarity_score ?? 0),
          }));

          const scoredAll = activeProfiles
            .map((p) => {
              const fromBackend = backendCandidates.find((b) => b.profile_id === p.profile_id);
              return {
                profile_id: p.profile_id,
                full_name: p.full_name,
                score:
                  fromBackend != null
                    ? fromBackend.score
                    : computeTokenSimilarity(extractedName, p.full_name),
              };
            })
            .sort((a, b) => b.score - a.score);

          const targetEntry = scoredAll.find((c) => c.profile_id === targetId);
          const targetScore =
            data.target_profile_score != null
              ? Number(data.target_profile_score)
              : targetEntry?.score ?? 0;

          const otherMatchesGt80 = scoredAll.filter(
            (c) => c.profile_id !== targetId && c.score > 80
          );

          let recommendedAction = isFirstProfile ? 'CREATE_NEW_PROFILE' : data.recommended_action;
          if (!recommendedAction) {
            if (targetScore >= 75) {
              recommendedAction = 'CONFIRM_TARGET_PROFILE';
            } else if (otherMatchesGt80.length > 0) {
              recommendedAction = 'USE_OTHER_PROFILE';
            } else {
              recommendedAction = 'CREATE_NEW_PROFILE';
            }
          }

          const defaultChosenId =
            recommendedAction === 'USE_OTHER_PROFILE' && otherMatchesGt80.length > 0
              ? otherMatchesGt80[0].profile_id
              : targetId || scoredAll[0]?.profile_id || null;

          setHitlModal({
            isLive: true,
            isFirstProfile,
            threadId: data.thread_id,
            extractedName: extractedName || 'Unknown',
            extractedAge:
              extractedAge === null || extractedAge === undefined ? '' : String(extractedAge),
            extractedGender,
            extractedLabName,
            extractedReportDate,
            targetProfileId: targetId,
            targetProfileName: data.target_profile_name || targetProf?.full_name || 'New Profile',
            targetScore,
            bestScore: Number(data.best_similarity_score ?? scoredAll[0]?.score ?? 0),
            reason: data.reason || recommendedAction,
            recommendedAction,
            otherMatchesGt80,
            candidates: scoredAll,
            chosenProfileId: defaultChosenId,
            createdProfileId: null,
            errorMessage: '',
            actionMode:
              isFirstProfile || recommendedAction === 'CREATE_NEW_PROFILE'
                ? 'CREATE_NEW'
                : 'SELECT_EXISTING',
            newProfileData: {
              full_name: data.suggested_new_profile?.full_name || extractedName || '',
              age:
                extractedAge !== '' && extractedAge !== null && extractedAge !== undefined
                  ? String(extractedAge)
                  : '',
              gender: extractedGender,
              abha_address: '',
              parental_consent: false,
            },
          });
        } else {
          const pid = data.profile_id || selectedProfile?.profile_id;
          const prof = profiles.find((p) => p.profile_id === pid);
          const immediateAnalytics = normalizeBackendAnalytics(data);
          if (pid && immediateAnalytics && immediateAnalytics.parameters.length > 0) {
            setLiveAnalyticsByProfile((prev) => ({
              ...prev,
              [pid]: {
                parameters: immediateAnalytics.parameters,
                persistentAlerts: immediateAnalytics.persistentAlerts,
              },
            }));
          }
          if (pid) {
            setSelectedProfileId(pid);
            await fetchLiveReportsForProfile(pid);
          }
          const wasDup = Boolean(data.deduplicated || data.status === 'DUPLICATE_SKIPPED');
          setUploadBanner({
            blockedDuplicate: data.status === 'DUPLICATE_SKIPPED',
            deduplicated: wasDup,
            reportId: data.report_id,
            profileName: prof?.full_name || pid,
            sourceName: data.source_name || data.lab_name || uploadSourceName || 'Uploaded Report',
            reportDate: data.report_date || uploadReportDate || '',
            uploadedAt: data.uploaded_at || data.created_at || new Date().toISOString(),
            addedCount: data.inserted_observations ?? (data.observations?.length || 0),
            skippedCount: data.updated_observations ?? 0,
          });
          setUploadFile(null);
          setUploadFileName('');
          if (fileInputRef.current) fileInputRef.current.value = '';
          if (!wasDup) {
            setActiveTab('ANALYTICS');
            if (typeof window !== 'undefined') {
              window.scrollTo({ top: 0, behavior: 'smooth' });
            }
          }
          if (wasDup) {
            showDuplicatePopup(data, {
              profileName: prof?.full_name || pid,
              reason: data.duplicate_reason,
              fileName: uploadFileName,
            });
          } else {
            showToast(`Report saved to ${prof?.full_name || pid}. Longitudinal trends updated.`, 'success');
          }
        }
      } catch (err) {
        showToast(err.message, 'error');
      } finally {
        setUploadBusy(false);
      }
      return;
    }

    // Demo mode simulation (supports both 0-profile direct upload -> create profile AND 3-tier matching)
    setUploadBusy(true);
    setUploadBanner(null);

    const extractedObs = [
      { loinc_code: '4548-4', parameter: 'HbA1c', value: 7.1, unit: '%', ref_low: 4.0, ref_high: 5.6 },
      { loinc_code: '1558-6', parameter: 'Fasting Blood Glucose', value: 142, unit: 'mg/dL', ref_low: 70, ref_high: 99 },
      { loinc_code: '1742-6', parameter: 'ALT (SGPT)', value: 48, unit: 'U/L', ref_low: 7, ref_high: 45 },
    ];

    const demoTestDate = uploadReportDate || getTodayYmd();
    const demoLabName = uploadSourceName.trim() || 'Uploaded Lab';

    const draftReport = {
      report_id: `RPT-${Math.random().toString(16).slice(2, 8).toUpperCase()}`,
      source_type: uploadSourceType,
      source_name: demoLabName,
      report_date: demoTestDate,
      file_name: uploadFileName || `${demoLabName.replace(/\s+/g, '_')}_${demoTestDate}.pdf`,
      observations: extractedObs,
    };

    setTimeout(() => {
      setUploadBusy(false);

      // 0-profile direct upload in Demo mode -> open Create New Profile pre-filled from report
      if (!hasActiveProfiles) {
        setHitlModal({
          isLive: false,
          isFirstProfile: true,
          extractedName: uploadPatientName.trim() || 'New Patient',
          extractedAge: uploadPatientAge,
          extractedGender: uploadPatientGender,
          extractedLabName: demoLabName,
          extractedReportDate: demoTestDate,
          targetProfileId: null,
          targetProfileName: 'New Profile',
          targetScore: 0,
          bestScore: 0,
          reason: 'NO_EXISTING_PROFILES',
          recommendedAction: 'CREATE_NEW_PROFILE',
          otherMatchesGt80: [],
          candidates: [],
          chosenProfileId: null,
          createdProfileId: null,
          errorMessage: '',
          actionMode: 'CREATE_NEW',
          newProfileData: {
            full_name: uploadPatientName.trim(),
            age: uploadPatientAge,
            gender: uploadPatientGender,
            abha_address: '',
            parental_consent: false,
          },
          draftReport,
        });
        return;
      }

      const targetProf =
        (selectedProfile && !selectedProfile.deleted_at ? selectedProfile : activeProfiles[0]) ||
        activeProfiles[0];

      const scoredAll = activeProfiles
        .map((p) => ({
          ...p,
          score: computeTokenSimilarity(uploadPatientName, p.full_name),
        }))
        .sort((a, b) => b.score - a.score);

      const targetScored = scoredAll.find((p) => p.profile_id === targetProf.profile_id);
      const targetScore = targetScored ? targetScored.score : 0;
      const otherMatchesGt80 = scoredAll.filter(
        (p) => p.profile_id !== targetProf.profile_id && p.score > 80
      );

      if (targetScore === 100) {
        const res = ingestReportWithDedup(targetProf.profile_id, draftReport);
        setSelectedProfileId(targetProf.profile_id);
        setUploadBanner({
          ...res,
          profileName: targetProf.full_name,
          sourceName: draftReport.source_name,
          reportDate: draftReport.report_date,
        });
        setUploadFile(null);
        setUploadFileName('');
        if (fileInputRef.current) fileInputRef.current.value = '';
        if (!res.blockedDuplicate) {
          setActiveTab('ANALYTICS');
          if (typeof window !== 'undefined') {
            window.scrollTo({ top: 0, behavior: 'smooth' });
          }
        }
        if (!res.blockedDuplicate) {
          showToast(`Report uploaded & saved to ${targetProf.full_name}. Main dashboard is now active.`, 'success');
        }
      } else {
        let recommendedAction = 'CONFIRM_TARGET_PROFILE';
        let reason = 'FUZZY_MATCH_CONFIRM (75%–99% on uploading profile)';
        let defaultChosenId = targetProf.profile_id;

        if (targetScore < 75) {
          if (otherMatchesGt80.length > 0) {
            recommendedAction = 'USE_OTHER_PROFILE';
            reason = 'SUGGEST_OTHER_PROFILE (<75% on uploading profile; >80% match on another profile)';
            defaultChosenId = otherMatchesGt80[0].profile_id;
          } else {
            recommendedAction = 'CREATE_NEW_PROFILE';
            reason = 'SUGGEST_CREATE_PROFILE (<75% on uploading profile; no other profile >80%)';
            defaultChosenId = scoredAll[0]?.profile_id || targetProf.profile_id;
          }
        }

        setHitlModal({
          isLive: false,
          isFirstProfile: false,
          extractedName: uploadPatientName,
          extractedAge: uploadPatientAge,
          extractedGender: uploadPatientGender,
          extractedLabName: demoLabName,
          extractedReportDate: demoTestDate,
          targetProfileId: targetProf.profile_id,
          targetProfileName: targetProf.full_name,
          targetScore,
          bestScore: scoredAll[0]?.score ?? 0,
          reason,
          recommendedAction,
          otherMatchesGt80,
          candidates: scoredAll,
          chosenProfileId: defaultChosenId,
          createdProfileId: null,
          errorMessage: '',
          actionMode: recommendedAction === 'CREATE_NEW_PROFILE' ? 'CREATE_NEW' : 'SELECT_EXISTING',
          newProfileData: {
            full_name: uploadPatientName.trim(),
            age: uploadPatientAge,
            gender: uploadPatientGender,
            abha_address: '',
            parental_consent: false,
          },
          draftReport,
        });
      }
    }, 2200);
  };

  const confirmHitlMapping = async () => {
    if (!hitlModal || hitlLockRef.current || hitlSubmitting) return;

    if (hitlDuplicateReport) {
      const dupMsg = `Duplicate report blocked: "${hitlDuplicateReport.source_name}" (Test Date ${formatShortDate(
        hitlDuplicateReport.report_date
      )}) already exists as ${hitlDuplicateReport.report_id}. Data was not duplicated.`;
      setHitlModal((h) => (h ? { ...h, errorMessage: dupMsg } : h));
      showToast(dupMsg, 'warning');
      return;
    }

    let finalProfileId = hitlModal.chosenProfileId;
    let finalProfileName =
      activeProfiles.find((p) => p.profile_id === finalProfileId)?.full_name || finalProfileId;

    hitlLockRef.current = true;
    setHitlSubmitting(true);
    setHitlModal((h) => (h ? { ...h, errorMessage: '' } : h));

    try {
      if (hitlModal.actionMode === 'CREATE_NEW') {
        if (hitlModal.createdProfileId) {
          finalProfileId = hitlModal.createdProfileId;
          finalProfileName =
            profiles.find((p) => p.profile_id === finalProfileId)?.full_name ||
            hitlModal.newProfileData?.full_name ||
            finalProfileId;
        } else {
          const np = hitlModal.newProfileData || {};
          if (!np.full_name || !np.full_name.trim()) {
            setHitlModal((h) =>
              h ? { ...h, errorMessage: 'Enter the patient full name to create a new profile.' } : h
            );
            return;
          }
          const numericAge = Number(np.age);
          if (np.age === '' || Number.isNaN(numericAge) || numericAge < 0 || numericAge > 120) {
            setHitlModal((h) =>
              h
                ? { ...h, errorMessage: 'Enter a valid patient age (0–120) extracted from the report.' }
                : h
            );
            return;
          }
          if (numericAge < 18 && !np.parental_consent) {
            setHitlModal((h) =>
              h
                ? {
                    ...h,
                    errorMessage:
                      'DPDP Rules 2025: Verifiable parental consent is required for profiles under 18.',
                  }
                : h
            );
            return;
          }

          const relationship = activeProfiles.length === 0 ? 'main' : np.relationship || '';
          const relationshipError = getRelationshipError(
            { relationship, gender: np.gender || 'other', age: numericAge },
            activeProfiles
          );
          if (relationshipError) {
            setHitlModal((h) => (h ? { ...h, errorMessage: relationshipError } : h));
            return;
          }

          let createdId = `PRF-${Math.random().toString(16).slice(2, 10).toUpperCase()}`;
          if (hitlModal.isLive) {
            const createRes = await fetch(`${API_BASE}/v1/profiles`, {
              method: 'POST',
              headers: {
                'Content-Type': 'application/json',
                Authorization: `Bearer ${token}`,
              },
              body: JSON.stringify({
                full_name: np.full_name.trim(),
                age: numericAge,
                gender: np.gender || 'other',
                abha_address: (np.abha_address || '').trim() || null,
                relationship,
                parental_consent_verified: Boolean(np.parental_consent),
              }),
            });
            const createRaw = await createRes.text();
            let createBody = {};
            try {
              createBody = createRaw ? JSON.parse(createRaw) : {};
            } catch {
              createBody = {};
            }
            if (!createRes.ok) {
              throw new Error(
                createBody.detail || `Could not create new profile (HTTP ${createRes.status}).`
              );
            }
            createdId = createBody.profile_id || createdId;
          }

          const newProfileObj = {
            profile_id: createdId,
            full_name: np.full_name.trim(),
            age: numericAge,
            gender: np.gender || 'other',
            abha_address: (np.abha_address || '').trim(),
            relationship,
            is_default: relationship === 'main',
            is_minor: numericAge < 18,
            parental_consent: Boolean(np.parental_consent),
            deleted_at: null,
            purge_after: null,
          };
          setProfiles((prev) =>
            prev.some((p) => p.profile_id === createdId) ? prev : [...prev, newProfileObj]
          );
          finalProfileId = createdId;
          finalProfileName = newProfileObj.full_name;

          setHitlModal((h) =>
            h
              ? {
                  ...h,
                  createdProfileId: createdId,
                  chosenProfileId: createdId,
                  actionMode: 'SELECT_EXISTING',
                  candidates: [
                    { profile_id: createdId, full_name: newProfileObj.full_name, score: 100 },
                    ...h.candidates.filter((c) => c.profile_id !== createdId),
                  ],
                }
              : h
          );
          showToast(`Created new profile ${createdId} (${newProfileObj.full_name}).`, 'success');
        }
      }

      if (hitlModal.isLive) {
        const res = await fetch(`${API_BASE}/v1/reports/confirm-profile`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({
            thread_id: hitlModal.threadId,
            confirmed_profile_id: finalProfileId,
          }),
        });
        const rawText = await res.text();
        let data = {};
        try {
          data = rawText ? JSON.parse(rawText) : {};
        } catch {
          data = {};
        }
        if (!res.ok) {
          const fallback =
            rawText && !rawText.trim().startsWith('<')
              ? rawText.slice(0, 180)
              : `HTTP ${res.status} from /api/v1/reports/confirm-profile`;
          throw new Error(data.detail || `Could not confirm profile mapping: ${fallback}`);
        }

        const immediateAnalytics = normalizeBackendAnalytics(data);
        if (immediateAnalytics && immediateAnalytics.parameters.length > 0) {
          setLiveAnalyticsByProfile((prev) => ({
            ...prev,
            [finalProfileId]: {
              parameters: immediateAnalytics.parameters,
              persistentAlerts: immediateAnalytics.persistentAlerts,
            },
          }));
        }

        setHitlModal(null);
        setSelectedProfileId(finalProfileId);
        const wasDup = Boolean(data.deduplicated || data.status === 'DUPLICATE_SKIPPED');
        setUploadBanner({
          blockedDuplicate: data.status === 'DUPLICATE_SKIPPED',
          deduplicated: wasDup,
          reportId: data.report_id,
          profileName: finalProfileName,
          sourceName:
            data.source_name || data.lab_name || hitlModal.extractedLabName || uploadSourceName || 'Lab Report',
          reportDate:
            data.report_date || hitlModal.extractedReportDate || uploadReportDate || '',
          uploadedAt: data.uploaded_at || data.created_at || new Date().toISOString(),
          addedCount: data.inserted_observations ?? (data.observations?.length || 0),
          skippedCount: data.updated_observations ?? 0,
        });
        setUploadFile(null);
        setUploadFileName('');
        if (fileInputRef.current) fileInputRef.current.value = '';
        setActiveTab('ANALYTICS');
        if (typeof window !== 'undefined') {
          window.scrollTo({ top: 0, behavior: 'smooth' });
        }
        await fetchLiveReportsForProfile(finalProfileId);
        if (wasDup) {
          showDuplicatePopup(data, {
            profileName: finalProfileName,
            reason: data.duplicate_reason,
            fileName: uploadFileName,
          });
        } else {
          showToast(`Report saved to ${finalProfileName}. Showing updated Longitudinal Trends.`, 'success');
        }
        return;
      }

      const res = ingestReportWithDedup(finalProfileId, hitlModal.draftReport);
      setHitlModal(null);
      setSelectedProfileId(finalProfileId);
      setUploadBanner({
        ...res,
        profileName: finalProfileName,
        sourceName: hitlModal.draftReport.source_name,
        reportDate: hitlModal.draftReport.report_date,
      });
      setUploadFile(null);
      setUploadFileName('');
      if (fileInputRef.current) fileInputRef.current.value = '';
      if (!res.blockedDuplicate) {
        setActiveTab('ANALYTICS');
        if (typeof window !== 'undefined') {
          window.scrollTo({ top: 0, behavior: 'smooth' });
        }
      }
      if (!res.blockedDuplicate) {
        showToast(`Report saved to ${finalProfileName}. Showing updated Longitudinal Trends.`, 'success');
      }
    } catch (err) {
      const msg = err?.message || 'Failed to save report mapping.';
      setHitlModal((h) => (h ? { ...h, errorMessage: msg } : h));
      showToast(msg, 'error');
    } finally {
      hitlLockRef.current = false;
      setHitlSubmitting(false);
    }
  };

  const handleAbhaPull = async () => {
    if (!selectedProfile || selectedProfile.deleted_at) {
      showToast('Select an active profile before initiating an ABDM pull.', 'error');
      return;
    }

    const abhaAddr = (selectedProfile.abha_address || '').trim();
    if ((mode === 'LIVE' || abdmMode === 'LIVE_V3') && !abhaAddr) {
      showToast('Add an ABHA Address (e.g., name@sbx or name@abdm) via Edit ABHA first.', 'error');
      return;
    }

    setAbdmBusy(true);
    setAbdmResult(null);

    try {
      if (mode === 'LIVE') {
        const res = await fetch(`${API_BASE}/v1/abdm/v3/consent/init`, {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            Authorization: `Bearer ${token}`,
          },
          body: JSON.stringify({
            profile_id: selectedProfile.profile_id,
            abha_address: abhaAddr,
            lookback_days: 90,
          }),
        });
        const data = await res.json().catch(() => ({}));
        if (!res.ok) {
          throw new Error(data.detail || `ABDM V3 consent init failed (HTTP ${res.status})`);
        }
        setAbdmConsentState({
          requestId: data.consent_request_id || data.request_id || 'PENDING',
          status: data.status || 'REQUESTED',
          abhaAddress: abhaAddr,
        });
        showToast(
          `ABDM V3 consent request sent to ${abhaAddr}. Approve it in your ABHA app, then click Refresh Consent Status.`,
          'success'
        );
        return;
      }

      if (abdmMode === 'LIVE_V3') {
        const reqId = `ABDM-V3-${Math.random().toString(16).slice(2, 10).toUpperCase()}`;
        setAbdmConsentState({
          requestId: reqId,
          status: 'REQUESTED (Approve in ABHA PHR App)',
          abhaAddress: abhaAddr,
        });
        showToast(`Demo ABDM V3 consent request ${reqId} initiated for ${abhaAddr}.`, 'info');
        return;
      }

      const baselineDate = new Date(Date.now() - 90 * 24 * 60 * 60 * 1000)
        .toISOString()
        .slice(0, 10);
      const fhirReport = {
        report_id: `RPT-ABDM-${Math.random().toString(16).slice(2, 8).toUpperCase()}`,
        source_type: 'ABDM_FHIR',
        source_name: 'ABDM Sandbox Diagnostics HIP',
        report_date: baselineDate,
        file_name: `FHIR_DiagnosticReport_${baselineDate}.json`,
        observations: [
          { loinc_code: '4548-4', parameter: 'HbA1c', value: 6.6, unit: '%', ref_low: 4.0, ref_high: 5.6 },
          { loinc_code: '1558-6', parameter: 'Fasting Blood Glucose', value: 124, unit: 'mg/dL', ref_low: 70, ref_high: 99 },
          { loinc_code: '13457-7', parameter: 'LDL Cholesterol', value: 129, unit: 'mg/dL', ref_low: 0, ref_high: 100 },
          { loinc_code: '718-7', parameter: 'Hemoglobin', value: 14.3, unit: 'g/dL', ref_low: 13.0, ref_high: 17.0 },
        ],
      };

      const res = ingestReportWithDedup(selectedProfile.profile_id, fhirReport);
      setAbdmResult({
        ...res,
        sourceName: fhirReport.source_name,
        reportDate: fhirReport.report_date,
        observations: fhirReport.observations,
      });
      if (!res.blockedDuplicate) {
        showToast('90-Day ABDM Sandbox FHIR R4 baseline pulled and deduplicated.', 'success');
      }
    } catch (err) {
      showToast(err.message || 'ABDM pull failed.', 'error');
    } finally {
      setAbdmBusy(false);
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
  // REUSABLE REPORT UPLOAD FORM (ACTIVE FOR BOTH 0-PROFILE & EXISTING PROFILES)
  // ============================================================================
  const renderReportUploadForm = (isFirstProfileMode = false) => (
    <form
      onSubmit={handleUploadSubmit}
      className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4"
    >
      <div className="flex items-center gap-2.5 border-b border-slate-100 pb-3">
        <div className="w-9 h-9 rounded-xl bg-blue-50 text-blue-600 flex items-center justify-center shrink-0">
          <FileUp className="w-5 h-5" />
        </div>
        <div>
          <h3 className="text-sm font-bold text-slate-900">
            {isFirstProfileMode ? t('uploadFirstTitle') : t('uploadCardTitle')}
          </h3>
          <p className="text-xs text-slate-500">
            {isFirstProfileMode ? (
              <>
                Upload any diagnostic PDF or scan directly. Vision OCR will extract the patient&apos;s{' '}
                <strong className="text-slate-700">Name, Age, Gender</strong> and biomarkers to create
                your first profile in one click.
              </>
            ) : (
              <>
                Uploading to{' '}
                <strong className="text-slate-800">{selectedProfile?.full_name}</strong> • Checks
                &lt;75% mismatch, suggests &gt;80% family matches, or creates a new profile.
              </>
            )}
          </p>
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div>
          <label className="block text-xs font-semibold text-slate-600 mb-1">Source Channel</label>
          <select
            value={uploadSourceType}
            onChange={(e) => setUploadSourceType(e.target.value)}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs bg-white"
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
            Lab / Source Name{' '}
            {mode === 'LIVE' && (
              <span className="font-normal text-slate-400">(Optional override)</span>
            )}
          </label>
          <input
            type="text"
            value={uploadSourceName}
            onChange={(e) => setUploadSourceName(e.target.value)}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
            placeholder={
              mode === 'LIVE'
                ? 'Leave blank to auto-detect lab from report'
                : 'e.g., Dr. Lal PathLabs'
            }
          />
        </div>
      </div>

      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div>
          <label className="block text-xs font-semibold text-slate-600 mb-1">
            Test / Report Date{' '}
            {mode === 'LIVE' && (
              <span className="font-normal text-slate-400">(Optional override)</span>
            )}
          </label>
          <input
            type="date"
            value={uploadReportDate}
            onChange={(e) => setUploadReportDate(e.target.value)}
            className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
          />
          <p className="text-[10px] text-slate-400 mt-1">
            Upload date is recorded automatically as today ({formatShortDate(getTodayYmd())}).
            {mode === 'LIVE' ? ' Leave blank to read Test Date from PDF.' : ''}
          </p>
        </div>
        {mode === 'DEMO' && (
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">
              {isFirstProfileMode
                ? 'Patient Name Printed on Report (Demo)'
                : 'Name Printed on Report (Test 75%/80% Gate)'}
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

      {mode === 'DEMO' && (
        <div className="grid grid-cols-2 gap-3">
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">
              Age Printed on Report (Demo)
            </label>
            <input
              type="number"
              min={0}
              max={120}
              value={uploadPatientAge}
              onChange={(e) => setUploadPatientAge(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
            />
          </div>
          <div>
            <label className="block text-xs font-semibold text-slate-600 mb-1">
              Gender Printed on Report (Demo)
            </label>
            <select
              value={uploadPatientGender}
              onChange={(e) => setUploadPatientGender(e.target.value)}
              className="w-full rounded-lg border border-slate-300 px-3 py-2 text-xs"
            >
              <option value="male">Male</option>
              <option value="female">Female</option>
              <option value="other">Other</option>
            </select>
          </div>
        </div>
      )}

      <div className="border-2 border-dashed border-slate-300 rounded-xl p-4 text-center bg-slate-50">
        <input
          ref={fileInputRef}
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
            ? isFirstProfileMode
              ? 'Supports PDF, JPG, or PNG lab reports. Extracts patient details to pre-fill your first profile automatically.'
              : 'Uploads directly to Cloud Run Gemini Vision OCR & deduplicates in PostgreSQL 18 by Source + Date.'
            : 'Tip: Upload any sample file to test OCR extraction and automatic profile creation / deduplication.'}
        </p>
      </div>

      <button
        type="submit"
        disabled={uploadBusy || (!isFirstProfileMode && Boolean(selectedProfile?.deleted_at))}
        className="w-full bg-blue-600 hover:bg-blue-700 disabled:opacity-40 text-white font-semibold py-2.5 rounded-xl text-xs transition"
      >
        {uploadBusy
          ? 'Running OCR & Analysis...'
          : isFirstProfileMode
          ? 'Upload Report & Auto-Create Profile'
          : 'Extract, Deduplicate & Save Report'}
      </button>

      {uploadBanner && (
        <div
          className={`rounded-xl p-3.5 text-xs border ${
            uploadBanner.blockedDuplicate
              ? 'bg-red-50 border-red-200 text-red-950'
              : uploadBanner.deduplicated
              ? 'bg-amber-50 border-amber-200 text-amber-950'
              : 'bg-emerald-50 border-emerald-200 text-emerald-950'
          }`}
        >
          <div className="font-bold flex items-center gap-1.5">
            {uploadBanner.blockedDuplicate ? (
              <AlertTriangle className="w-4 h-4 shrink-0 text-red-600" />
            ) : (
              <CheckCircle2 className="w-4 h-4 shrink-0" />
            )}
            {uploadBanner.blockedDuplicate
              ? `Duplicate Report Prevented (${uploadBanner.sourceName} • Test Date ${formatShortDate(
                  uploadBanner.reportDate
                )})`
              : uploadBanner.deduplicated
              ? `Deduplicated by Lab & Test Date (${uploadBanner.sourceName} • ${formatShortDate(
                  uploadBanner.reportDate
                )})`
              : `Saved New Report ${uploadBanner.reportId}`}
          </div>
          <p className="mt-1">
            Profile: <strong>{uploadBanner.profileName}</strong> • Test Date:{' '}
            <strong>{formatShortDate(uploadBanner.reportDate)}</strong> • Uploaded On:{' '}
            <strong>{formatDateTime(uploadBanner.uploadedAt)}</strong>
          </p>
          <p className="mt-0.5 text-[11px]">
            {uploadBanner.blockedDuplicate
              ? `Existing report ${uploadBanner.reportId} already covers this upload — zero duplicate biomarkers created.`
              : `${uploadBanner.addedCount} new parameter(s) added, ${uploadBanner.skippedCount} duplicate reading(s) skipped.`}
          </p>
        </div>
      )}
    </form>
  );

  // ============================================================================
  // RENDER: LOGIN SCREEN
  // ============================================================================
  if (!token) {
    return (
      <div className="min-h-screen bg-gradient-to-br from-slate-900 via-blue-950 to-slate-900 flex items-center justify-center p-4">
        <style>{MOBILE_CSS}</style>
        <div className="w-full max-w-md bg-white rounded-2xl shadow-2xl overflow-hidden border border-slate-200">
          <div className="bg-blue-700 px-6 py-5 text-white space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <div className="flex items-center gap-2.5">
                <HeartPulse className="w-7 h-7 text-emerald-300 shrink-0" />
                <div>
                  <h1 className="text-xl font-bold tracking-tight">MedSaar</h1>
                  <p className="text-xs text-blue-100">
                    Personal Health Vault &amp; Longitudinal Lab Trend Analyzer
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={handleModeButtonClick}
                className="text-xs bg-blue-800 hover:bg-blue-900 px-2.5 py-1 rounded-full border border-blue-500 font-medium shrink-0"
              >
                {mode === 'DEMO' ? 'Mode: Interactive Demo' : 'Mode: Live API'}
              </button>
            </div>
            <p className="text-[11px] text-blue-100/90 leading-relaxed">
              Consolidate blood &amp; diagnostic reports from local labs, Tata 1mg, MediBuddy,
              hospitals, and ABDM/ABHA into one encrypted family vault—with longitudinal biomarker
              charts and physician-ready Doctor PDF summaries.
            </p>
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

        {demoGateOpen && (
          <div
            onClick={closeDemoGate}
            onKeyDown={(e) => e.key === 'Escape' && closeDemoGate()}
            className="ms-overlay fixed inset-0 z-50 bg-slate-950/70 backdrop-blur-sm flex items-center justify-center p-4"
          >
            <form
              onSubmit={handleDemoPasswordSubmit}
              onClick={(e) => e.stopPropagation()}
              role="dialog"
              aria-modal="true"
              aria-labelledby="demo-gate-title"
              className="bg-white rounded-2xl max-w-sm w-full shadow-2xl border border-slate-200 p-5 space-y-4"
            >
              <div className="flex items-start justify-between gap-3">
                <div className="flex items-start gap-2.5">
                  <Shield className="w-5 h-5 text-blue-600 shrink-0 mt-0.5" />
                  <div>
                    <h2 id="demo-gate-title" className="text-sm font-bold text-slate-900">
                      Admin Password Required
                    </h2>
                    <p className="text-[11px] text-slate-500 mt-0.5">
                      Enter the admin password to open Interactive Demo mode.
                    </p>
                  </div>
                </div>
                <button
                  type="button"
                  onClick={closeDemoGate}
                  aria-label="Close and stay in Live mode"
                  className="p-1.5 rounded-lg text-slate-500 hover:bg-slate-100"
                >
                  <X className="w-4 h-4" />
                </button>
              </div>

              <input
                type="password"
                autoFocus
                autoComplete="off"
                value={demoPassword}
                onChange={(e) => setDemoPassword(e.target.value)}
                placeholder="Admin password"
                aria-label="Admin password"
                className="w-full rounded-xl border border-slate-300 px-3.5 py-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-blue-500"
              />

              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={closeDemoGate}
                  className="px-4 py-2 rounded-xl border border-slate-300 text-xs font-semibold text-slate-700 hover:bg-slate-50"
                >
                  Stay in Live Mode
                </button>
                <button
                  type="submit"
                  disabled={!demoPassword}
                  className="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white text-xs font-semibold"
                >
                  Unlock Demo
                </button>
              </div>
            </form>
          </div>
        )}
      </div>
    );
  }

  // ============================================================================
  // RENDER: MAIN AUTHENTICATED CLINICAL WORKSPACE
  // ============================================================================
  const visibleReports = showDeletedReports
    ? profileReports
    : profileReports.filter((r) => !r.deleted_at);

  const filteredReports = visibleReports.filter((rep) => {
    const q = reportSearch.trim().toLowerCase();
    if (!q) return true;
    const inHeader =
      (rep.source_name || '').toLowerCase().includes(q) ||
      (rep.file_name || '').toLowerCase().includes(q) ||
      (rep.report_id || '').toLowerCase().includes(q) ||
      (rep.report_date || '').toLowerCase().includes(q) ||
      formatShortDate(rep.report_date).toLowerCase().includes(q);
    const inObs = (rep.observations || []).some(
      (o) =>
        (o.parameter || '').toLowerCase().includes(q) ||
        (o.raw_parameter || '').toLowerCase().includes(q)
    );
    return inHeader || inObs;
  });

  const deletedReportsCount = profileReports.filter((r) => Boolean(r.deleted_at)).length;
  const activeReportsCount = profileReports.filter((r) => !r.deleted_at).length;

  const toggleReportExpand = (reportId, currentExpanded) => {
    setExpandedReportIds((prev) => ({ ...prev, [reportId]: !currentExpanded }));
  };

  const setAllReportsExpanded = (expand) => {
    const next = {};
    for (const rep of filteredReports) {
      next[rep.report_id] = expand;
    }
    setExpandedReportIds(next);
  };

  const activeFontFamilyObj =
    FONT_FAMILY_OPTIONS.find((f) => f.value === uiPrefs.font_family) || FONT_FAMILY_OPTIONS[0];
  const activeFontSizeObj =
    FONT_SIZE_OPTIONS.find((s) => s.value === uiPrefs.font_size) || FONT_SIZE_OPTIONS[1];

  return (
    <div
      className={`min-h-screen pb-16 transition-colors duration-200 ${
        isDark ? 'medsaar-dark bg-slate-950 text-slate-100' : 'bg-slate-50 text-slate-900'
      }`}
      style={{
        fontFamily: activeFontFamilyObj.css,
        zoom: activeFontSizeObj.scale,
      }}
    >
      <style>{WORKSPACE_THEME_CSS}</style>
      <style>{MOBILE_CSS}</style>

      <OrganUploadBusyOverlay
        visible={uploadBusy || hitlSubmitting}
        fileName={uploadFileName}
        phaseLabel={
          hitlSubmitting
            ? 'Saving Report & Updating Longitudinal Trends'
            : 'Uploading File & Running Clinical Vision OCR'
        }
      />

      {toast && (
        <div
          className={`ms-toast fixed bottom-5 right-5 z-[60] max-w-md rounded-xl px-4 py-3 text-xs font-semibold shadow-xl border flex items-center gap-2 ${
            toast.tone === 'error'
              ? 'bg-red-600 text-white border-red-700'
              : toast.tone === 'warning'
              ? 'bg-amber-500 text-slate-950 border-amber-600'
              : toast.tone === 'success'
              ? 'bg-emerald-600 text-white border-emerald-700'
              : 'bg-slate-900 text-white border-slate-800'
          }`}
        >
          <span>{toast.message}</span>
          <button
            type="button"
            onClick={() => setToast(null)}
            className="p-0.5 rounded hover:bg-black/15"
            aria-label="Dismiss notification"
          >
            <X className="w-3.5 h-3.5" />
          </button>
        </div>
      )}

      {duplicateAlert && (
        <div
          onClick={() => setDuplicateAlert(null)}
          className="ms-overlay fixed inset-0 z-[58] bg-slate-950/70 backdrop-blur-sm flex items-center justify-center p-4"
        >
          <div
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="duplicate-title"
            onClick={(e) => e.stopPropagation()}
            className="bg-white rounded-2xl max-w-md w-full shadow-2xl border border-slate-200 overflow-hidden text-xs"
          >
            <div className="bg-red-50 px-5 py-4 border-b border-red-200 flex items-center gap-3">
              <AlertTriangle className="w-6 h-6 text-red-600 shrink-0" />
              <h3 id="duplicate-title" className="text-sm font-bold text-red-950">
                Duplicate Report: Not Added
              </h3>
            </div>
            <div className="p-5 space-y-3 text-slate-700">
              <p className="font-semibold">{duplicateAlert.reason}</p>
              <div className="bg-slate-50 border border-slate-200 rounded-xl p-3 space-y-1 text-[11px]">
                {duplicateAlert.fileName && <p className="break-all">Your file: {duplicateAlert.fileName}</p>}
                <p>Existing report: {duplicateAlert.sourceName || 'Lab Report'}</p>
                <p>Test date: {formatShortDate(duplicateAlert.reportDate)}</p>
                <p>Uploaded on: {formatDateTime(duplicateAlert.uploadedAt)}</p>
                {duplicateAlert.profileName && <p>Profile: {duplicateAlert.profileName}</p>}
              </div>
              <div className="flex justify-end">
                <button
                  type="button"
                  autoFocus
                  onClick={() => setDuplicateAlert(null)}
                  className="px-5 py-2 rounded-xl bg-red-600 hover:bg-red-700 text-white font-semibold"
                >
                  OK
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Top Sticky Clinical Header */}
      <header className="sticky top-0 z-30 bg-white/95 backdrop-blur border-b border-slate-200 shadow-xs">
        <div className="max-w-7xl mx-auto px-3 sm:px-6 py-2 sm:py-3 flex flex-wrap items-center justify-between gap-2 sm:gap-3">
          <div className="flex items-center gap-2.5">
            <div className="w-9 h-9 rounded-xl bg-blue-600 text-white flex items-center justify-center shadow-sm">
              <HeartPulse className="w-5 h-5" />
            </div>
            <div>
              <div className="flex flex-col items-start sm:flex-row sm:items-center sm:gap-2 sm:flex-wrap">
                <h1 className="text-base font-bold tracking-tight text-slate-900">MedSaar</h1>
                <span
                  className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                    mode === 'LIVE'
                      ? 'bg-emerald-100 text-emerald-800'
                      : 'bg-amber-100 text-amber-800'
                  }`}
                >
                  <span className="sm:hidden">{mode === 'LIVE' ? 'LIVE' : 'DEMO'}</span>
                  <span className="hidden sm:inline">
                    {mode === 'LIVE' ? 'LIVE CLOUD VAULT' : 'INTERACTIVE DEMO'}
                  </span>
                </span>
                {selectedProfile && !selectedProfile.deleted_at && (
                  <span className="hidden sm:inline-flex items-center text-[10px] font-semibold bg-slate-100 text-slate-700 px-2 py-0.5 rounded-full">
                    Active: {selectedProfile.full_name}
                  </span>
                )}
              </div>
              <p className="hidden sm:block text-[11px] text-slate-500">{t('headerSubtitle')}</p>
            </div>
          </div>

          <div className="flex items-center gap-1 sm:gap-2 flex-wrap">
            {/* Quick Dark / Light Theme Toggle */}
            <button
              type="button"
              onClick={handleQuickToggleTheme}
              title={isDark ? t('switchToLight') : t('switchToDark')}
              aria-label={isDark ? t('switchToLight') : t('switchToDark')}
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-700 bg-slate-100 hover:bg-slate-200 border border-slate-200 px-2.5 py-1.5 rounded-lg transition"
            >
              {isDark ? (
                <Sun className="w-3.5 h-3.5 text-amber-400" />
              ) : (
                <Moon className="w-3.5 h-3.5 text-indigo-600" />
              )}
              <span className="hidden md:inline">
                {isDark ? t('switchToLight') : t('switchToDark')}
              </span>
            </button>

            {/* Preferences Settings Gear Icon (Theme, Font, Size, Language) */}
            <button
              type="button"
              onClick={openSettingsModal}
              title={t('settings')}
              aria-label={t('settings')}
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-700 bg-slate-100 hover:bg-slate-200 border border-slate-200 px-2.5 py-1.5 rounded-lg transition"
            >
              <Settings className="w-3.5 h-3.5" />
              <span className="hidden md:inline">{t('settings')}</span>
            </button>

            {mode === 'LIVE' && selectedProfile && (
              <button
                type="button"
                onClick={() => fetchLiveReportsForProfile(selectedProfile.profile_id)}
                aria-label={t('sync')}
                disabled={loadingReports}
                className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-700 bg-slate-100 hover:bg-slate-200 px-3 py-1.5 rounded-lg transition disabled:opacity-50"
              >
                <RefreshCw className={`w-3.5 h-3.5 ${loadingReports ? 'animate-spin' : ''}`} />
                <span className="hidden sm:inline">{t('sync')}</span>
              </button>
            )}
            {selectedProfile && !selectedProfile.deleted_at && (
              <button
                type="button"
                onClick={handleDoctorExport}
                aria-label={t('doctorPdf')}
                className="inline-flex items-center gap-1.5 text-xs font-semibold text-white bg-slate-900 hover:bg-slate-800 px-3 py-1.5 rounded-lg transition"
              >
                <Download className="w-3.5 h-3.5" />
                <span className="sm:hidden">PDF</span>
                <span className="hidden sm:inline">{t('doctorPdf')}</span>
              </button>
            )}
            <button
              type="button"
              onClick={handleLogout}
              aria-label={t('signOut')}
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-600 hover:text-red-700 hover:bg-red-50 border border-slate-200 px-3 py-1.5 rounded-lg transition"
            >
              <LogOut className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">{t('signOut')}</span>
            </button>
          </div>
        </div>
      </header>

      {/* Unremovable Clinical Safety & Non-Diagnostic Guardrail Banner */}
      <div className="bg-amber-50 border-b border-amber-200 px-4 py-2">
        <div className="max-w-7xl mx-auto flex items-center gap-2 text-[11px] font-medium text-amber-950">
          <ShieldAlert className="w-4 h-4 text-amber-700 shrink-0" />
          <span>{t('disclaimer')}</span>
        </div>
      </div>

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
                  {t('familyProfiles')} ({activeProfiles.length} Active
                  {deletedProfiles.length ? ` • ${deletedProfiles.length} Soft-Deleted` : ''})
                </h2>
                <p className="hidden sm:block text-xs text-slate-500">{t('familyProfilesDesc')}</p>
              </div>
            </div>
            <button
              onClick={() => openCreateProfileModal(false)}
              className="inline-flex items-center gap-1.5 text-xs font-semibold text-blue-700 bg-blue-50 hover:bg-blue-100 border border-blue-200 px-3 py-1.5 rounded-lg transition"
            >
              <Plus className="w-3.5 h-3.5" /> {t('newProfile')}
            </button>
          </div>

          {profiles.length === 0 ? (
            <div className="rounded-xl border border-dashed border-blue-300 bg-blue-50/50 p-5 flex flex-wrap items-center justify-between gap-4">
              <div className="flex items-start gap-3">
                <div className="w-10 h-10 rounded-xl bg-blue-100 text-blue-700 flex items-center justify-center shrink-0">
                  <UserPlus className="w-5 h-5" />
                </div>
                <div>
                  <p className="text-sm font-bold text-slate-900">
                    No patient profiles yet — upload a report directly or create one manually
                  </p>
                  <p className="text-xs text-slate-600 mt-0.5 max-w-2xl">
                    Use the active <strong>Upload Your First Lab Report</strong> panel below to scan
                    a PDF/image and automatically pre-fill Name, Age, and Gender for your first
                    profile, or create a profile manually right now.
                  </p>
                </div>
              </div>
              <button
                onClick={() => openCreateProfileModal(false)}
                className="inline-flex items-center gap-1.5 text-xs font-semibold bg-white hover:bg-slate-50 text-blue-700 border border-blue-200 px-4 py-2 rounded-xl transition shrink-0"
              >
                <UserPlus className="w-4 h-4" /> Create Profile Manually
              </button>
            </div>
          ) : (
            <div className="flex overflow-x-auto snap-x snap-mandatory pb-1 sm:pb-0 sm:grid sm:grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
              {profiles.map((prof) => {
                const isSelected = selectedProfile?.profile_id === prof.profile_id;
                const isDeleted = Boolean(prof.deleted_at);
                const daysLeft = getDaysUntilPurge(prof.purge_after);

                return (
                  <div
                    key={prof.profile_id}
                    onClick={() => setSelectedProfileId(prof.profile_id)}
                    className={`shrink-0 snap-start sm:w-auto rounded-xl border p-3.5 cursor-pointer transition space-y-2.5 ${
                      profiles.length > 1 ? 'w-[85%]' : 'w-full'
                    } ${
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
                            <Edit3 className="w-3 h-3" /> {t('editProfile')}
                          </button>
                          <button
                            onClick={() => setConfirmModal({ type: 'PROFILE', target: prof })}
                            className="inline-flex items-center gap-1 text-[11px] font-semibold text-red-700 hover:bg-red-50 px-2 py-1 rounded-md transition"
                          >
                            <Trash2 className="w-3 h-3" /> {t('deleteProfile')}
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
                            <RotateCcw className="w-3 h-3" /> {t('restore')}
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
        {/* 0-PROFILE DIRECT REPORT UPLOAD + CAPABILITIES OVERVIEW           */}
        {/* ================================================================ */}
        {!selectedProfile && (
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 items-start">
            <div className="lg:col-span-7">{renderReportUploadForm(true)}</div>

            <div className="lg:col-span-5 space-y-3">
              <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm flex items-start gap-3">
                <div className="w-9 h-9 rounded-xl bg-blue-50 text-blue-600 flex items-center justify-center shrink-0">
                  <Activity className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-sm font-bold text-slate-900">Longitudinal Lab Trends</h3>
                  <p className="text-xs text-slate-500 mt-0.5">
                    Unifies test aliases (e.g., Vitamin B-12 / B12, TLC / WBC) and plots every
                    historical reading against allowable reference ranges.
                  </p>
                </div>
              </div>
              <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm flex items-start gap-3">
                <div className="w-9 h-9 rounded-xl bg-emerald-50 text-emerald-600 flex items-center justify-center shrink-0">
                  <Download className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-sm font-bold text-slate-900">
                    Structured Doctor PDF Export
                  </h3>
                  <p className="text-xs text-slate-500 mt-0.5">
                    Generates an A4 clinical review PDF with vector trend charts for biomarkers with
                    2+ out-of-range values, specialist routing, and a full historical matrix.
                  </p>
                </div>
              </div>
              <div className="bg-white rounded-2xl border border-slate-200 p-4 shadow-sm flex items-start gap-3">
                <div className="w-9 h-9 rounded-xl bg-indigo-50 text-indigo-600 flex items-center justify-center shrink-0">
                  <Cloud className="w-5 h-5" />
                </div>
                <div>
                  <h3 className="text-sm font-bold text-slate-900">
                    Deduplicated Vault &amp; ABDM / ABHA Pull
                  </h3>
                  <p className="text-xs text-slate-500 mt-0.5">
                    Prevents duplicate uploads by Source + Date, supports 30-day soft-delete
                    recovery, and pulls FHIR R4 reports via ABDM V3.
                  </p>
                </div>
              </div>
            </div>
          </div>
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
              <div className="grid grid-cols-3 w-full sm:w-auto sm:inline-flex sm:flex-wrap bg-white p-1 rounded-xl border border-slate-200 shadow-sm gap-1">
                {[
                  {
                    id: 'ANALYTICS',
                    label: `${t('tabTrends')} (${analytics.parameters.length})`,
                    icon: Activity,
                  },
                  {
                    id: 'REPORTS',
                    label: `${t('tabVault')} (${profileReports.filter((r) => !r.deleted_at).length}${
                      deletedReportsCount ? ` + ${deletedReportsCount} Deleted` : ''
                    })`,
                    icon: FileText,
                  },
                  { id: 'UPLOAD_ABDM', label: t('tabUpload'), icon: FileUp },
                ].map((tab) => {
                  const Icon = tab.icon;
                  const active = activeTab === tab.id;
                  return (
                    <button
                      key={tab.id}
                      onClick={() => setActiveTab(tab.id)}
                      className={`inline-flex flex-col sm:flex-row items-center justify-center text-center leading-tight sm:leading-4 gap-1 sm:gap-1.5 px-1 sm:px-3.5 py-2 rounded-lg text-[11px] sm:text-xs font-semibold transition ${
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
            {/* TAB 1: LONGITUDINAL TRENDS & RECURRING OUT-OF-RANGE ALERTS   */}
            {/* ============================================================ */}
            {activeTab === 'ANALYTICS' && (
              <div className="space-y-5">
                {analytics.persistentAlerts.length > 0 && (
                  <div className="bg-red-50 border border-red-200 rounded-2xl p-4 sm:p-5 space-y-3">
                    <div className="flex items-center gap-2">
                      <AlertTriangle className="w-5 h-5 text-red-600 shrink-0" />
                      <div>
                        <h3 className="text-sm font-bold text-red-950">
                          {t('recurringTitle')} ({analytics.persistentAlerts.length})
                        </h3>
                        <p className="text-xs text-red-800">
                          Biomarkers with 2 or more outside-range readings across history
                          (included with vector trend charts in Doctor PDF). Validate with a
                          verified clinician.
                        </p>
                      </div>
                    </div>
                    <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                      {analytics.persistentAlerts.map((alert) => (
                        <div
                          key={alert.parameter}
                          className="bg-white rounded-xl border border-red-200 p-3.5 text-xs space-y-1.5"
                        >
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-bold text-slate-900">{alert.parameter}</span>
                            <span className="px-2 py-0.5 rounded-full bg-red-100 text-red-700 font-bold text-[10px]">
                              {alert.flag} • {alert.total_out_of_range ?? alert.consecutive_count}/
                              {alert.total_readings ?? alert.consecutive_count} OOR
                            </span>
                          </div>
                          <p className="text-slate-600">{alert.note}</p>
                          <div className="pt-1 text-[11px] font-semibold text-blue-800">
                            Suggested Consultation: {alert.suggested_specialist}
                          </div>
                        </div>
                      ))}
                    </div>
                  </div>
                )}

                {loadingReports && analytics.parameters.length === 0 ? (
                  <div className="bg-white rounded-2xl border border-slate-200 p-10 text-center text-xs text-slate-500">
                    Loading longitudinal lab trends from vault...
                  </div>
                ) : analytics.parameters.length === 0 ? (
                  <div className="bg-white rounded-2xl border border-slate-200 p-8 text-center space-y-3">
                    <Activity className="w-8 h-8 text-slate-400 mx-auto" />
                    <p className="text-sm font-bold text-slate-800">
                      No longitudinal lab trends yet for {selectedProfile.full_name}
                    </p>
                    <p className="text-xs text-slate-500 max-w-md mx-auto">
                      Upload a lab PDF/scan or pull an ABHA diagnostic report to track biomarker
                      trends against allowable ranges.
                    </p>
                    <button
                      type="button"
                      onClick={() => setActiveTab('UPLOAD_ABDM')}
                      className="inline-flex items-center gap-1.5 text-xs font-semibold bg-blue-600 hover:bg-blue-700 text-white px-4 py-2 rounded-xl transition"
                    >
                      <FileUp className="w-4 h-4" /> Upload First Report
                    </button>
                  </div>
                ) : (
                  <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
                    <div className="lg:col-span-4 bg-white rounded-2xl border border-slate-200 p-4 shadow-sm space-y-2.5 max-h-[560px] overflow-y-auto">
                      <div className="flex items-center justify-between border-b border-slate-100 pb-2">
                        <h3 className="text-xs font-bold uppercase tracking-wider text-slate-500">
                          Canonical Biomarkers ({analytics.parameters.length})
                        </h3>
                        <span className="text-[10px] text-slate-400">LOINC-Unified</span>
                      </div>
                      {analytics.parameters.map((param) => {
                        const isSelected = activeParam?.parameter === param.parameter;
                        const isAbnormal = param.latest_flag !== 'NORMAL';
                        return (
                          <button
                            key={param.parameter}
                            type="button"
                            onClick={() => {
                              setSelectedParamName(param.parameter);
                              if (window.matchMedia?.(MOBILE_QUERY).matches) {
                                setTimeout(
                                  () => paramDetailRef.current?.scrollIntoView({ behavior: 'smooth' }),
                                  50
                                );
                              }
                            }}
                            className={`w-full text-left rounded-xl border p-3 transition ${
                              isSelected
                                ? 'bg-blue-50 border-blue-500 ring-1 ring-blue-500/20'
                                : 'bg-white border-slate-200 hover:border-blue-300'
                            }`}
                          >
                            <div className="flex items-start justify-between gap-2">
                              <div>
                                <div className="text-xs font-bold text-slate-900">
                                  {param.parameter}
                                </div>
                                <div className="text-[10px] text-slate-500 mt-0.5">
                                  {param.history.length} reading
                                  {param.history.length === 1 ? '' : 's'} • Latest{' '}
                                  {formatShortDate(param.latest_date)}
                                </div>
                              </div>
                              <div className="text-right">
                                <div
                                  className={`text-xs font-bold ${
                                    isAbnormal ? 'text-red-700' : 'text-slate-900'
                                  }`}
                                >
                                  {param.latest_value} {param.unit}
                                </div>
                                <span
                                  className={`inline-block mt-0.5 px-1.5 py-0.5 rounded text-[9px] font-bold ${
                                    isAbnormal
                                      ? 'bg-red-100 text-red-700'
                                      : 'bg-emerald-100 text-emerald-700'
                                  }`}
                                >
                                  {param.latest_flag}
                                </span>
                              </div>
                            </div>
                          </button>
                        );
                      })}
                    </div>

                    {activeParam && (
                      <div ref={paramDetailRef} className="scroll-mt-20 lg:col-span-8 bg-white rounded-2xl border border-slate-200 p-4 sm:p-5 shadow-sm space-y-4">
                        <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-3">
                          <div>
                            <div className="flex items-center gap-2 flex-wrap">
                              <h3 className="text-base font-bold text-slate-900">
                                {activeParam.parameter}
                              </h3>
                              <span className="text-[10px] font-mono bg-slate-100 text-slate-600 px-2 py-0.5 rounded">
                                LOINC {activeParam.loinc_code || '—'}
                              </span>
                            </div>
                            <p className="text-xs text-slate-500 mt-0.5">
                              Allowable Range:{' '}
                              <strong>
                                {activeParam.ref_low ?? '—'} – {activeParam.ref_high ?? '—'}{' '}
                                {activeParam.unit}
                              </strong>
                            </p>
                          </div>
                          <div className="flex items-center gap-2 text-xs">
                            <span
                              className={`inline-flex items-center gap-1 px-2.5 py-1 rounded-lg font-bold ${
                                activeParam.latest_flag !== 'NORMAL'
                                  ? 'bg-red-100 text-red-700'
                                  : 'bg-emerald-100 text-emerald-700'
                              }`}
                            >
                              {activeParam.trend_direction.startsWith('Rising') ? (
                                <TrendingUp className="w-3.5 h-3.5" />
                              ) : activeParam.trend_direction.startsWith('Falling') ? (
                                <TrendingDown className="w-3.5 h-3.5" />
                              ) : (
                                <Activity className="w-3.5 h-3.5" />
                              )}
                              {activeParam.trend_direction}
                            </span>
                          </div>
                        </div>

                        <TrendLineChart param={activeParam} isDark={isDark} />

                        <div className="overflow-x-auto rounded-xl border border-slate-200">
                          <table className="ms-stack w-full text-xs text-left border-collapse">
                            <thead>
                              <tr className="bg-slate-50 text-[10px] font-bold uppercase tracking-wider text-slate-500 border-b border-slate-200">
                                <th className="py-2 px-3">Test Date</th>
                                <th className="py-2 px-3">Lab / Source</th>
                                <th className="py-2 px-3">Observed Value</th>
                                <th className="py-2 px-3">Allowable Range</th>
                                <th className="py-2 px-3">Status</th>
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100">
                              {[...activeParam.history].reverse().map((h, idx) => {
                                const isAbnormal = h.flag !== 'NORMAL';
                                return (
                                  <tr
                                    key={`${h.report_id}-${idx}`}
                                    className={isAbnormal ? 'bg-red-50/40' : ''}
                                  >
                                    <td data-label="Test date" className="py-2 px-3 font-semibold text-slate-900 whitespace-nowrap">
                                      {formatShortDate(h.report_date)}
                                    </td>
                                    <td data-label="Lab" className="py-2 px-3 text-slate-700">
                                      <div>{h.source_name || 'Lab Report'}</div>
                                      {h.raw_parameter &&
                                        h.raw_parameter.toLowerCase() !==
                                          activeParam.parameter.toLowerCase() && (
                                          <div className="text-[10px] text-slate-400">
                                            Lab label: {h.raw_parameter}
                                          </div>
                                        )}
                                    </td>
                                    <td data-label="Value"
                                      className={`py-2 px-3 font-bold whitespace-nowrap ${
                                        isAbnormal ? 'text-red-700' : 'text-slate-900'
                                      }`}
                                    >
                                      {h.value} {h.unit}
                                    </td>
                                    <td data-label="Range" className="py-2 px-3 text-slate-600 whitespace-nowrap">
                                      {h.ref_low ?? '—'} – {h.ref_high ?? '—'} {h.unit}
                                    </td>
                                    <td data-label="Status" className="py-2 px-3 whitespace-nowrap">
                                      <span
                                        className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                          isAbnormal
                                            ? 'bg-red-100 text-red-700'
                                            : 'bg-emerald-100 text-emerald-700'
                                        }`}
                                      >
                                        {h.flag}
                                      </span>
                                    </td>
                                  </tr>
                                );
                              })}
                            </tbody>
                          </table>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            {/* ============================================================ */}
            {/* TAB 2: REPORTS VAULT (STRUCTURED MASTER-DETAIL TABULAR VIEW) */}
            {/* ============================================================ */}
            {activeTab === 'REPORTS' && (
              <div className="bg-white rounded-2xl border border-slate-200 p-4 sm:p-5 shadow-sm space-y-4">
                <div className="flex flex-wrap items-start justify-between gap-3 border-b border-slate-100 pb-3">
                  <div>
                    <h3 className="text-sm font-bold text-slate-900">
                      Ingested Reports for {selectedProfile.full_name}
                    </h3>
                    <p className="text-xs text-slate-500 mt-0.5">
                      Displays both <strong>Test Date</strong> (printed on report) and{' '}
                      <strong>Uploaded On</strong> (actual upload date/time). Duplicate uploads (same file, or
                      a matching file or lab name for the same test date) are prevented.
                    </p>
                  </div>
                  <div className="flex flex-wrap items-center gap-3 text-xs">
                    <label className="inline-flex items-center gap-1.5 font-medium text-slate-700 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={reportAbnormalOnly}
                        onChange={(e) => setReportAbnormalOnly(e.target.checked)}
                        className="rounded border-slate-300"
                      />
                      Out-of-Range Only
                    </label>
                    <label className="inline-flex items-center gap-1.5 font-medium text-slate-700 cursor-pointer">
                      <input
                        type="checkbox"
                        checked={showDeletedReports}
                        onChange={(e) => setShowDeletedReports(e.target.checked)}
                        className="rounded border-slate-300"
                      />
                      Show Deleted ({deletedReportsCount})
                    </label>
                  </div>
                </div>

                <div className="flex flex-wrap items-center justify-between gap-2.5">
                  <div className="relative flex-1 min-w-[220px] max-w-md">
                    <Search className="w-3.5 h-3.5 text-slate-400 absolute left-3 top-1/2 -translate-y-1/2" />
                    <input
                      type="text"
                      value={reportSearch}
                      onChange={(e) => setReportSearch(e.target.value)}
                      placeholder="Filter by lab name, test date, file, or biomarker..."
                      className="w-full rounded-xl border border-slate-300 pl-8 pr-3 py-1.5 text-xs focus:outline-none focus:ring-2 focus:ring-blue-500"
                    />
                  </div>
                  <div className="flex items-center gap-2 text-[11px]">
                    <span className="text-slate-500 font-medium">
                      Showing {filteredReports.length} of {visibleReports.length} report(s) ({activeReportsCount} active)
                    </span>
                    <button
                      type="button"
                      onClick={() => setAllReportsExpanded(true)}
                      className="px-2.5 py-1 rounded-lg border border-slate-200 text-slate-700 hover:bg-slate-50 font-semibold"
                    >
                      Expand All
                    </button>
                    <button
                      type="button"
                      onClick={() => setAllReportsExpanded(false)}
                      className="px-2.5 py-1 rounded-lg border border-slate-200 text-slate-700 hover:bg-slate-50 font-semibold"
                    >
                      Collapse All
                    </button>
                  </div>
                </div>

                {filteredReports.length === 0 ? (
                  <p className="text-xs text-slate-500 py-8 text-center">
                    No reports match your current filter.
                  </p>
                ) : (
                  <div className="overflow-x-auto rounded-xl border border-slate-200">
                    <table className="ms-stack w-full text-xs text-left border-collapse">
                      <thead>
                        <tr className="bg-slate-50 text-[11px] font-bold uppercase tracking-wider text-slate-500 border-b border-slate-200">
                          <th className="py-2.5 pl-3 pr-2 w-8" />
                          <th className="py-2.5 px-3 whitespace-nowrap">Test Date</th>
                          <th className="py-2.5 px-3 whitespace-nowrap">Uploaded On</th>
                          <th className="py-2.5 px-3">Lab / Source</th>
                          <th className="py-2.5 px-3 whitespace-nowrap">Biomarkers</th>
                          <th className="py-2.5 px-3 whitespace-nowrap">Status</th>
                          <th className="py-2.5 pl-3 pr-4 text-right whitespace-nowrap">Actions</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-200">
                        {filteredReports.map((rep, idx) => {
                          const isDeleted = Boolean(rep.deleted_at);
                          const daysLeft = getDaysUntilPurge(rep.purge_after);
                          // Records without a stored flag (e.g. demo seed data) are flagged from their range
                          const allObs = (rep.observations || []).map((o) => ({
                            ...o,
                            flag: o.flag || evaluateFlag(o.value, o.ref_low, o.ref_high),
                          }));
                          const abnormalCount = allObs.filter((o) => o.flag !== 'NORMAL').length;
                          const shownObs = reportAbnormalOnly
                            ? allObs.filter((o) => o.flag !== 'NORMAL')
                            : allObs;
                          const isExpanded =
                            expandedReportIds[rep.report_id] !== undefined
                              ? Boolean(expandedReportIds[rep.report_id])
                              : idx === 0 && !isDeleted;

                          return (
                            <React.Fragment key={rep.report_id}>
                              <tr
                                onClick={() => toggleReportExpand(rep.report_id, isExpanded)}
                                className={`cursor-pointer transition ${
                                  isDeleted
                                    ? 'bg-slate-100/80 text-slate-500 opacity-75'
                                    : isExpanded
                                    ? 'bg-blue-50/40'
                                    : 'bg-white hover:bg-slate-50/80'
                                }`}
                              >
                                <td data-nolabel="true" className="py-3 pl-3 pr-2 align-middle text-slate-500">
                                  {isExpanded ? (
                                    <ChevronDown className="w-4 h-4 text-blue-600" />
                                  ) : (
                                    <ChevronRight className="w-4 h-4" />
                                  )}
                                </td>
                                <td data-label="Test date" className="py-3 px-3 align-middle whitespace-nowrap">
                                  <div className="font-bold text-slate-900">
                                    {formatShortDate(rep.report_date)}
                                  </div>
                                  <div className="text-[10px] font-mono text-slate-400">
                                    {rep.report_id}
                                  </div>
                                </td>
                                <td data-label="Uploaded" className="py-3 px-3 align-middle whitespace-nowrap text-slate-700">
                                  <div className="font-medium">
                                    {formatDateTime(rep.uploaded_at || rep.created_at)}
                                  </div>
                                  <div className="text-[10px] text-slate-400">
                                    {rep.source_type}
                                  </div>
                                </td>
                                <td data-label="Lab" className="py-3 px-3 align-middle">
                                  <div
                                    className={`font-bold ${
                                      isDeleted ? 'line-through text-slate-500' : 'text-slate-900'
                                    }`}
                                  >
                                    {rep.source_name}
                                  </div>
                                  <div className="text-[11px] text-slate-500 truncate max-w-[240px]">
                                    {rep.file_name || '—'}
                                  </div>
                                </td>
                                <td data-label="Tests" className="py-3 px-3 align-middle whitespace-nowrap">
                                  <div className="flex items-center gap-1.5 flex-wrap">
                                    <span className="px-2 py-0.5 rounded-md bg-slate-100 text-slate-700 font-semibold text-[11px]">
                                      {allObs.length} test{allObs.length === 1 ? '' : 's'}
                                    </span>
                                    {abnormalCount > 0 && !isDeleted && (
                                      <span className="px-2 py-0.5 rounded-md bg-red-100 text-red-700 font-bold text-[10px]">
                                        {abnormalCount} Out of Range
                                      </span>
                                    )}
                                  </div>
                                </td>
                                <td data-label="Status" className="py-3 px-3 align-middle whitespace-nowrap">
                                  {!isDeleted ? (
                                    <div className="flex items-center gap-1.5">
                                      <span className="px-2 py-0.5 rounded-full bg-emerald-100 text-emerald-800 font-semibold text-[10px]">
                                        Active
                                      </span>
                                      {rep.deduplicated_merges > 0 && (
                                        <span className="px-2 py-0.5 rounded-full bg-blue-100 text-blue-800 font-semibold text-[10px]">
                                          Deduped
                                        </span>
                                      )}
                                    </div>
                                  ) : (
                                    <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded-full bg-slate-200 text-slate-700 font-semibold text-[10px]">
                                      <Clock className="w-3 h-3" /> Purge in {daysLeft}d
                                    </span>
                                  )}
                                </td>
                                <td data-label="Actions"
                                  className="py-3 pl-3 pr-4 align-middle text-right whitespace-nowrap"
                                  onClick={(e) => e.stopPropagation()}
                                >
                                  <div className="inline-flex items-center gap-1.5">
                                    <button
                                      type="button"
                                      onClick={() => toggleReportExpand(rep.report_id, isExpanded)}
                                      className="px-2.5 py-1 rounded-lg border border-slate-200 bg-white hover:bg-slate-50 text-slate-700 font-semibold text-[11px]"
                                    >
                                      {isExpanded ? 'Hide Table' : 'View Table'}
                                    </button>
                                    {!isDeleted ? (
                                      <button
                                        type="button"
                                        onClick={() =>
                                          setConfirmModal({ type: 'REPORT', target: rep })
                                        }
                                        className="inline-flex items-center gap-1 text-[11px] font-semibold text-red-700 bg-red-50 hover:bg-red-100 border border-red-200 px-2.5 py-1 rounded-lg"
                                      >
                                        <Trash2 className="w-3 h-3" /> Delete
                                      </button>
                                    ) : (
                                      <button
                                        type="button"
                                        onClick={() => handleRestoreReport(rep)}
                                        disabled={Boolean(selectedProfile.deleted_at)}
                                        className="inline-flex items-center gap-1 text-[11px] font-semibold bg-emerald-600 hover:bg-emerald-700 disabled:opacity-40 text-white px-2.5 py-1 rounded-lg"
                                      >
                                        <RotateCcw className="w-3 h-3" /> Restore
                                      </button>
                                    )}
                                  </div>
                                </td>
                              </tr>

                              {isExpanded && (
                                <tr className="bg-slate-50/70">
                                  <td colSpan={7} className="px-4 py-3 border-t border-slate-200/80">
                                    {shownObs.length === 0 ? (
                                      <p className="text-[11px] text-slate-500 py-2 text-center">
                                        {allObs.length === 0
                                          ? 'No structured biomarkers stored for this report.'
                                          : 'All parameters in this report are within the allowable reference range.'}
                                      </p>
                                    ) : (
                                      <div className="overflow-x-auto bg-white rounded-xl border border-slate-200">
                                        <table className="ms-stack w-full text-xs text-left border-collapse">
                                          <thead>
                                            <tr className="bg-slate-100/70 text-[10px] font-bold uppercase tracking-wider text-slate-500 border-b border-slate-200">
                                              <th className="py-2 px-3">Biomarker Parameter</th>
                                              <th className="py-2 px-3 whitespace-nowrap">LOINC</th>
                                              <th className="py-2 px-3 whitespace-nowrap">Observed Value</th>
                                              <th className="py-2 px-3 whitespace-nowrap">Unit</th>
                                              <th className="py-2 px-3 whitespace-nowrap">Allowable Range</th>
                                              <th className="py-2 px-3 whitespace-nowrap">Status</th>
                                            </tr>
                                          </thead>
                                          <tbody className="divide-y divide-slate-100">
                                            {shownObs.map((obs, obsIdx) => {
                                              const isAbnormal = obs.flag !== 'NORMAL';
                                              return (
                                                <tr
                                                  key={`${rep.report_id}-obs-${obsIdx}`}
                                                  className={
                                                    isAbnormal ? 'bg-red-50/40' : 'hover:bg-slate-50/60'
                                                  }
                                                >
                                                  <td data-label="Parameter" className="py-2 px-3">
                                                    <div className="font-semibold text-slate-900">
                                                      {obs.parameter}
                                                    </div>
                                                    {obs.raw_parameter &&
                                                      obs.raw_parameter.toLowerCase() !==
                                                        obs.parameter.toLowerCase() && (
                                                        <div className="text-[10px] text-slate-400">
                                                          Lab label: {obs.raw_parameter}
                                                        </div>
                                                      )}
                                                  </td>
                                                  <td data-label="LOINC" className="py-2 px-3 font-mono text-[11px] text-slate-500 whitespace-nowrap">
                                                    {obs.loinc_code || '—'}
                                                  </td>
                                                  <td data-label="Value"
                                                    className={`py-2 px-3 font-bold whitespace-nowrap ${
                                                      isAbnormal ? 'text-red-700' : 'text-slate-900'
                                                    }`}
                                                  >
                                                    {obs.value}
                                                  </td>
                                                  <td data-label="Unit" className="py-2 px-3 text-slate-600 whitespace-nowrap">
                                                    {obs.unit || '—'}
                                                  </td>
                                                  <td data-label="Range" className="py-2 px-3 text-slate-600 whitespace-nowrap">
                                                    {obs.ref_low != null || obs.ref_high != null
                                                      ? `${obs.ref_low ?? '—'} – ${obs.ref_high ?? '—'}`
                                                      : '—'}
                                                  </td>
                                                  <td data-label="Status" className="py-2 px-3 whitespace-nowrap">
                                                    <span
                                                      className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                                        isAbnormal
                                                          ? 'bg-red-100 text-red-700'
                                                          : 'bg-emerald-100 text-emerald-700'
                                                      }`}
                                                    >
                                                      {obs.flag}
                                                    </span>
                                                  </td>
                                                </tr>
                                              );
                                            })}
                                          </tbody>
                                        </table>
                                      </div>
                                    )}
                                  </td>
                                </tr>
                              )}
                            </React.Fragment>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>
            )}

            {/* ============================================================ */}
            {/* TAB 3: UPLOAD (WITH SOURCE+DATE DEDUP) & LIVE ABHA V3 PULL   */}
            {/* ============================================================ */}
            {activeTab === 'UPLOAD_ABDM' && (
              <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
                {renderReportUploadForm(false)}

                {/* Card 2: ABDM / ABHA V3 FHIR R4 Pull */}
                <div className="bg-white rounded-2xl border border-slate-200 p-5 shadow-sm space-y-4">
                  <div className="flex items-center justify-between border-b border-slate-100 pb-3">
                    <div className="flex items-center gap-2">
                      <Cloud className="w-5 h-5 text-emerald-600" />
                      <div>
                        <h3 className="text-sm font-bold text-slate-900">
                          {t('abdmCardTitle')}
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
        <div className="ms-overlay fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-sm flex items-center justify-center p-4">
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
          onClick={() => !profileSaving && setProfileModal(null)}
          className="ms-overlay fixed inset-0 z-50 bg-slate-900/60 flex items-center justify-center p-4"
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
                disabled={profileSaving}
                onClick={() => setProfileModal(null)}
                aria-label="Close modal"
                title="Close and upload a report directly"
                className="p-1.5 rounded-lg text-slate-500 hover:text-slate-800 hover:bg-slate-100 disabled:opacity-40 transition"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 space-y-3.5 text-xs">
              {profileModalError && (
                <div className="rounded-xl bg-red-50 border border-red-200 text-red-800 p-3 text-xs font-medium">
                  {profileModalError}
                </div>
              )}

              {profileModal.isMandatory && (
                <p className="text-[11px] text-blue-900 bg-blue-50 border border-blue-200 rounded-lg p-2.5">
                  Create your first profile manually below, or click <strong>Skip for Now</strong>{' '}
                  to upload a lab report directly and auto-create a profile from it.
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

              <RelationshipSelect
                value={
                  activeProfiles.length === 0 ? 'main' : profileModal.data.relationship || ''
                }
                activeProfiles={activeProfiles}
                editingId={profileModal.profileId || null}
                onChange={(relationship) =>
                  setProfileModal((m) => ({ ...m, data: { ...m.data, relationship } }))
                }
              />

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
                  disabled={profileSaving}
                  onClick={() => setProfileModal(null)}
                  className="px-4 py-2 rounded-xl border border-slate-300 font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-40"
                >
                  {profileModal.isMandatory ? 'Skip for Now' : 'Cancel'}
                </button>
                <button
                  type="submit"
                  disabled={profileSaving}
                  className="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white font-semibold"
                >
                  {profileSaving
                    ? 'Saving...'
                    : profileModal.mode === 'CREATE'
                    ? 'Create Profile'
                    : 'Save Changes'}
                </button>
              </div>
            </div>
          </form>
        </div>
      )}

      {/* ================================================================== */}
      {/* MODAL 3: SMART PROFILE MATCHING & 0-PROFILE AUTO-CREATE            */}
      {/* ================================================================== */}
      {hitlModal && (
        <div className="ms-overlay fixed inset-0 z-50 bg-slate-900/60 backdrop-blur-sm flex items-center justify-center p-4">
          <div className="bg-white rounded-2xl max-w-lg w-full shadow-2xl border border-slate-200 overflow-hidden text-xs">
            <div
              className={`px-5 py-4 border-b flex items-start justify-between gap-3 ${
                hitlModal.isFirstProfile
                  ? 'bg-emerald-50 border-emerald-200'
                  : hitlModal.recommendedAction === 'CREATE_NEW_PROFILE'
                  ? 'bg-amber-50 border-amber-200'
                  : hitlModal.recommendedAction === 'USE_OTHER_PROFILE'
                  ? 'bg-emerald-50 border-emerald-200'
                  : 'bg-blue-50 border-blue-200'
              }`}
            >
              <div className="flex items-start gap-2.5">
                <Shield
                  className={`w-5 h-5 shrink-0 mt-0.5 ${
                    hitlModal.isFirstProfile
                      ? 'text-emerald-700'
                      : hitlModal.recommendedAction === 'CREATE_NEW_PROFILE'
                      ? 'text-amber-700'
                      : hitlModal.recommendedAction === 'USE_OTHER_PROFILE'
                      ? 'text-emerald-700'
                      : 'text-blue-700'
                  }`}
                />
                <div>
                  <h3 className="text-sm font-bold text-slate-900">
                    {hitlModal.isFirstProfile
                      ? 'Create Your First Profile from Report'
                      : hitlModal.recommendedAction === 'CREATE_NEW_PROFILE'
                      ? 'New Patient Profile Suggested'
                      : hitlModal.recommendedAction === 'USE_OTHER_PROFILE'
                      ? 'Matching Family Profile Found (> 80%)'
                      : `Confirm Profile Mapping (${hitlModal.targetScore}% Match)`}
                  </h3>
                  <p className="text-[11px] text-slate-600 mt-0.5">
                    {hitlModal.isFirstProfile ? (
                      <>
                        Report analyzed for <strong>&quot;{hitlModal.extractedName}&quot;</strong>.
                        Confirm the extracted details below to create your default profile and save
                        the report.
                      </>
                    ) : (
                      <>
                        Uploading to <strong>{hitlModal.targetProfileName}</strong> matched{' '}
                        <strong
                          className={
                            hitlModal.targetScore < 75 ? 'text-red-700' : 'text-blue-700'
                          }
                        >
                          {hitlModal.targetScore}%
                        </strong>{' '}
                        with report patient <strong>&quot;{hitlModal.extractedName}&quot;</strong>.
                      </>
                    )}
                  </p>
                </div>
              </div>
              <button
                type="button"
                onClick={() => setHitlModal(null)}
                aria-label="Close mapping modal"
                className="p-1 rounded-lg text-slate-500 hover:bg-black/5"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="ms-sheet-body p-5 space-y-4 max-h-[75vh] overflow-y-auto">
              {!hitlModal.isFirstProfile && hitlModal.recommendedAction === 'USE_OTHER_PROFILE' && (
                <div className="bg-emerald-50 border border-emerald-200 rounded-xl p-3 text-emerald-950">
                  Match with <strong>{hitlModal.targetProfileName}</strong> is below 75% (
                  {hitlModal.targetScore}%), but another profile on your account matched{' '}
                  <strong>&gt; 80%</strong>. We recommend mapping this report to the highlighted
                  profile below.
                </div>
              )}

              {!hitlModal.isFirstProfile &&
                hitlModal.recommendedAction === 'CREATE_NEW_PROFILE' && (
                  <div className="bg-amber-50 border border-amber-200 rounded-xl p-3 text-amber-950">
                    Match with <strong>{hitlModal.targetProfileName}</strong> is below 75% (
                    {hitlModal.targetScore}%), and no other existing profile matched{' '}
                    <strong>&gt; 80%</strong>. Create a new profile below using the details
                    extracted from this report (Name, Age, Gender).
                  </div>
                )}

              {!hitlModal.isFirstProfile &&
                hitlModal.recommendedAction === 'CONFIRM_TARGET_PROFILE' && (
                  <div className="bg-blue-50 border border-blue-200 rounded-xl p-3 text-blue-950">
                    The name printed on the report has a minor variation (
                    <strong>{hitlModal.targetScore}%</strong> match with{' '}
                    <strong>{hitlModal.targetProfileName}</strong>). Confirm the target profile
                    below to save.
                  </div>
                )}

              <div className="bg-slate-50 border border-slate-200 rounded-xl px-3 py-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-[11px] text-slate-600">
                <span>
                  Report Name: <strong className="text-slate-900">{hitlModal.extractedName}</strong>
                </span>
                <span>
                  Age:{' '}
                  <strong className="text-slate-900">
                    {hitlModal.extractedAge !== '' ? `${hitlModal.extractedAge} yrs` : 'Not detected'}
                  </strong>
                </span>
                <span>
                  Gender:{' '}
                  <strong className="text-slate-900 capitalize">
                    {hitlModal.extractedGender || 'Other'}
                  </strong>
                </span>
                {hitlModal.extractedLabName && (
                  <span>
                    Lab: <strong className="text-slate-900">{hitlModal.extractedLabName}</strong>
                  </span>
                )}
                {hitlModal.extractedReportDate && (
                  <span>
                    Test Date:{' '}
                    <strong className="text-slate-900">
                      {formatShortDate(hitlModal.extractedReportDate)}
                    </strong>
                  </span>
                )}
              </div>

              {hitlDuplicateReport && (
                <div className="rounded-xl bg-red-50 border border-red-200 text-red-900 p-3 text-xs font-medium flex items-start gap-2">
                  <AlertTriangle className="w-4 h-4 text-red-600 shrink-0 mt-0.5" />
                  <div>
                    <div className="font-bold">Duplicate Report Prevented</div>
                    <p className="mt-0.5 text-[11px]">
                      This profile already has an active report from{' '}
                      <strong>{hitlDuplicateReport.source_name}</strong> for Test Date{' '}
                      <strong>{formatShortDate(hitlDuplicateReport.report_date)}</strong> (
                      <span className="font-mono">{hitlDuplicateReport.report_id}</span>). Select a
                      different profile or cancel to avoid duplicating biomarker data.
                    </p>
                  </div>
                </div>
              )}

              {hitlModal.createdProfileId && (
                <div className="rounded-xl bg-emerald-50 border border-emerald-200 text-emerald-900 p-3 text-xs font-medium">
                  Profile <strong className="font-mono">{hitlModal.createdProfileId}</strong> was
                  already created and selected below. Click <strong>Confirm &amp; Deduplicate</strong>{' '}
                  to attach this report without creating a duplicate profile.
                </div>
              )}

              {hitlModal.errorMessage && (
                <div className="rounded-xl bg-red-50 border border-red-200 text-red-800 p-3 text-xs font-medium">
                  {hitlModal.errorMessage}
                </div>
              )}

              {/* Action Mode Switcher (only shown when existing profiles exist) */}
              {hitlModal.candidates.length > 0 && (
                <div className="grid grid-cols-2 gap-2 bg-slate-100 p-1 rounded-xl">
                  <button
                    type="button"
                    disabled={hitlSubmitting}
                    onClick={() =>
                      setHitlModal((h) => ({ ...h, actionMode: 'SELECT_EXISTING', errorMessage: '' }))
                    }
                    className={`py-2 px-3 rounded-lg font-semibold transition ${
                      hitlModal.actionMode === 'SELECT_EXISTING'
                        ? 'bg-white text-blue-700 shadow-sm'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    Use Existing Profile
                  </button>
                  <button
                    type="button"
                    disabled={hitlSubmitting || Boolean(hitlModal.createdProfileId)}
                    onClick={() =>
                      setHitlModal((h) => ({ ...h, actionMode: 'CREATE_NEW', errorMessage: '' }))
                    }
                    className={`py-2 px-3 rounded-lg font-semibold transition inline-flex items-center justify-center gap-1.5 disabled:opacity-40 ${
                      hitlModal.actionMode === 'CREATE_NEW'
                        ? 'bg-white text-blue-700 shadow-sm'
                        : 'text-slate-600 hover:text-slate-900'
                    }`}
                  >
                    <UserPlus className="w-3.5 h-3.5" /> Create New Profile
                  </button>
                </div>
              )}

              {hitlModal.actionMode === 'SELECT_EXISTING' && hitlModal.candidates.length > 0 ? (
                <div className="space-y-2">
                  {hitlModal.candidates.map((cand) => {
                    const isRecommendedOther =
                      cand.profile_id !== hitlModal.targetProfileId && cand.score > 80;
                    const isUploadingTarget = cand.profile_id === hitlModal.targetProfileId;
                    const isSelected = hitlModal.chosenProfileId === cand.profile_id;

                    return (
                      <label
                        key={cand.profile_id}
                        className={`flex items-center justify-between p-3 rounded-xl border cursor-pointer transition ${
                          isSelected
                            ? isRecommendedOther
                              ? 'bg-emerald-50 border-emerald-500 ring-1 ring-emerald-500/30'
                              : 'bg-blue-50 border-blue-500'
                            : 'border-slate-200 hover:border-slate-300'
                        }`}
                      >
                        <div className="flex items-center gap-2.5">
                          <input
                            type="radio"
                            name="hitlProfile"
                            checked={isSelected}
                            onChange={() =>
                              setHitlModal((h) => ({ ...h, chosenProfileId: cand.profile_id }))
                            }
                          />
                          <div>
                            <div className="flex items-center gap-1.5 flex-wrap">
                              <span className="font-bold text-slate-900">{cand.full_name}</span>
                              {isRecommendedOther && (
                                <span className="text-[10px] font-bold bg-emerald-100 text-emerald-800 px-1.5 py-0.5 rounded">
                                  Recommended (&gt;80%)
                                </span>
                              )}
                              {isUploadingTarget && (
                                <span className="text-[10px] font-semibold bg-slate-200 text-slate-700 px-1.5 py-0.5 rounded">
                                  Current Tab
                                </span>
                              )}
                            </div>
                            <div className="text-[11px] text-slate-500 font-mono">
                              {cand.profile_id}
                            </div>
                          </div>
                        </div>
                        <span
                          className={`font-bold ${
                            cand.score > 80
                              ? 'text-emerald-700'
                              : cand.score >= 75
                              ? 'text-blue-700'
                              : 'text-slate-500'
                          }`}
                        >
                          {cand.score}%
                        </span>
                      </label>
                    );
                  })}
                </div>
              ) : (
                <div className="space-y-3 bg-slate-50 border border-slate-200 rounded-xl p-3.5">
                  <div>
                    <label className="block font-semibold text-slate-600 mb-1">
                      Full Name (Extracted from Report)
                    </label>
                    <input
                      type="text"
                      required
                      value={hitlModal.newProfileData?.full_name || ''}
                      onChange={(e) =>
                        setHitlModal((h) => ({
                          ...h,
                          newProfileData: { ...h.newProfileData, full_name: e.target.value },
                        }))
                      }
                      placeholder="e.g., Sradhanjali Behera"
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2"
                    />
                  </div>

                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <label className="block font-semibold text-slate-600 mb-1">
                        Age (Years)
                      </label>
                      <input
                        type="number"
                        min={0}
                        max={120}
                        required
                        value={hitlModal.newProfileData?.age ?? ''}
                        onChange={(e) =>
                          setHitlModal((h) => ({
                            ...h,
                            newProfileData: { ...h.newProfileData, age: e.target.value },
                          }))
                        }
                        placeholder="e.g., 42"
                        className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2"
                      />
                    </div>
                    <div>
                      <label className="block font-semibold text-slate-600 mb-1">Gender</label>
                      <select
                        value={hitlModal.newProfileData?.gender || 'other'}
                        onChange={(e) =>
                          setHitlModal((h) => ({
                            ...h,
                            newProfileData: { ...h.newProfileData, gender: e.target.value },
                          }))
                        }
                        className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2"
                      >
                        <option value="male">Male</option>
                        <option value="female">Female</option>
                        <option value="other">Other</option>
                      </select>
                    </div>
                  </div>

                  <RelationshipSelect
                    value={
                      activeProfiles.length === 0
                        ? 'main'
                        : hitlModal.newProfileData?.relationship || ''
                    }
                    activeProfiles={activeProfiles}
                    onChange={(relationship) =>
                      setHitlModal((h) => ({
                        ...h,
                        errorMessage: '',
                        newProfileData: { ...h.newProfileData, relationship },
                      }))
                    }
                  />

                  <div>
                    <label className="block font-semibold text-slate-600 mb-1">
                      ABHA Address (Optional)
                    </label>
                    <input
                      type="text"
                      value={hitlModal.newProfileData?.abha_address || ''}
                      onChange={(e) =>
                        setHitlModal((h) => ({
                          ...h,
                          newProfileData: { ...h.newProfileData, abha_address: e.target.value },
                        }))
                      }
                      placeholder="name@abdm"
                      className="w-full rounded-lg border border-slate-300 bg-white px-3 py-2 font-mono"
                    />
                  </div>

                  {hitlModal.newProfileData?.age !== '' &&
                    Number(hitlModal.newProfileData?.age) < 18 && (
                      <label className="flex items-start gap-2 bg-amber-50 border border-amber-200 rounded-xl p-2.5 text-[11px] text-amber-900">
                        <input
                          type="checkbox"
                          checked={Boolean(hitlModal.newProfileData?.parental_consent)}
                          onChange={(e) =>
                            setHitlModal((h) => ({
                              ...h,
                              newProfileData: {
                                ...h.newProfileData,
                                parental_consent: e.target.checked,
                              },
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
                </div>
              )}

              <div className="flex items-center justify-end gap-2 pt-2 border-t border-slate-100">
                <button
                  type="button"
                  onClick={() => setHitlModal(null)}
                  disabled={hitlSubmitting}
                  className="px-4 py-2 rounded-xl border border-slate-300 font-semibold text-slate-700 hover:bg-slate-50"
                >
                  Cancel
                </button>
                <button
                  type="button"
                  onClick={confirmHitlMapping}
                  disabled={hitlSubmitting || Boolean(hitlDuplicateReport)}
                  className={`px-4 py-2 rounded-xl text-white font-semibold disabled:opacity-50 ${
                    hitlDuplicateReport
                      ? 'bg-red-600'
                      : hitlModal.actionMode === 'CREATE_NEW'
                      ? 'bg-emerald-600 hover:bg-emerald-700'
                      : 'bg-blue-600 hover:bg-blue-700'
                  }`}
                >
                  {hitlSubmitting
                    ? 'Saving...'
                    : hitlDuplicateReport
                    ? 'Duplicate Report Blocked'
                    : hitlModal.actionMode === 'CREATE_NEW'
                    ? 'Create Profile & Save Report'
                    : 'Confirm & Deduplicate'}
                </button>
              </div>
            </div>
          </div>
        </div>
      )}

      {/* ================================================================== */}
      {/* MODAL 4: DISPLAY & PROFILE PREFERENCES (THEME, FONT, LANGUAGE)     */}
      {/* ================================================================== */}
      {settingsModalOpen && (
        <div
          onClick={() => !savingPrefs && setSettingsModalOpen(false)}
          className="ms-overlay fixed inset-0 z-50 bg-slate-950/70 backdrop-blur-sm flex items-center justify-center p-4"
        >
          <form
            onSubmit={handleSaveSettingsModal}
            onClick={(e) => e.stopPropagation()}
            className="bg-white rounded-2xl max-w-md w-full shadow-2xl border border-slate-200 overflow-hidden text-xs"
          >
            <div className="px-5 py-4 border-b border-slate-100 flex items-center justify-between gap-2">
              <div className="flex items-center gap-2.5">
                <div className="w-8 h-8 rounded-xl bg-blue-50 text-blue-600 flex items-center justify-center">
                  <Settings className="w-4 h-4" />
                </div>
                <div>
                  <h3 className="text-sm font-bold text-slate-900">{t('settingsTitle')}</h3>
                  <p className="text-[11px] text-slate-500">{t('settingsSubtitle')}</p>
                </div>
              </div>
              <button
                type="button"
                disabled={savingPrefs}
                onClick={() => setSettingsModalOpen(false)}
                aria-label="Close preferences"
                className="p-1.5 rounded-lg text-slate-500 hover:bg-slate-100"
              >
                <X className="w-4 h-4" />
              </button>
            </div>

            <div className="p-5 space-y-4">
              {selectedProfile && !selectedProfile.deleted_at && (
                <div className="rounded-xl bg-blue-50 border border-blue-200 px-3 py-2 text-[11px] text-blue-900 flex items-center justify-between">
                  <span>Saving preferences to profile:</span>
                  <strong className="font-semibold">{selectedProfile.full_name}</strong>
                </div>
              )}

              {/* 1. Theme Selector */}
              <div className="space-y-1.5">
                <label className="flex items-center gap-1.5 font-semibold text-slate-600">
                  {settingsDraft.theme === 'dark' ? (
                    <Moon className="w-3.5 h-3.5 text-indigo-500" />
                  ) : (
                    <Sun className="w-3.5 h-3.5 text-amber-500" />
                  )}
                  {t('themeLabel')}
                </label>
                <div className="grid grid-cols-2 gap-2">
                  {[
                    { value: 'dark', label: 'Dark Clinical', desc: 'Low-glare dark workspace', Icon: Moon },
                    { value: 'light', label: 'Light Clinical', desc: 'Bright daytime contrast', Icon: Sun },
                  ].map(({ value, label, desc, Icon }) => {
                    const active = settingsDraft.theme === value;
                    return (
                      <button
                        key={value}
                        type="button"
                        onClick={() => setSettingsDraft((d) => ({ ...d, theme: value }))}
                        className={`p-3 rounded-xl border text-left transition ${
                          active
                            ? 'bg-blue-50 border-blue-500 ring-1 ring-blue-500/30'
                            : 'bg-slate-50 border-slate-200 hover:border-blue-300'
                        }`}
                      >
                        <div className="flex items-center gap-1.5 font-bold text-slate-900">
                          <Icon className="w-3.5 h-3.5" />
                          {label}
                        </div>
                        <div className="text-[10px] text-slate-500 mt-0.5">{desc}</div>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* 2. Font Style Selector */}
              <div className="space-y-1.5">
                <label className="flex items-center gap-1.5 font-semibold text-slate-600">
                  <Type className="w-3.5 h-3.5 text-blue-500" />
                  {t('fontFamilyLabel')}
                </label>
                <div className="grid grid-cols-3 gap-2">
                  {FONT_FAMILY_OPTIONS.map((opt) => {
                    const active = settingsDraft.font_family === opt.value;
                    return (
                      <button
                        key={opt.value}
                        type="button"
                        onClick={() => setSettingsDraft((d) => ({ ...d, font_family: opt.value }))}
                        style={{ fontFamily: opt.css }}
                        className={`p-2.5 rounded-xl border text-center transition ${
                          active
                            ? 'bg-blue-50 border-blue-500 ring-1 ring-blue-500/30 font-bold text-slate-900'
                            : 'bg-slate-50 border-slate-200 text-slate-700 hover:border-blue-300'
                        }`}
                      >
                        <div className="text-sm font-bold">Aa</div>
                        <div className="text-[10px] mt-0.5">{opt.label}</div>
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* 3. Font Size Selector */}
              <div className="space-y-1.5">
                <label className="block font-semibold text-slate-600">{t('fontSizeLabel')}</label>
                <div className="grid grid-cols-3 gap-2">
                  {FONT_SIZE_OPTIONS.map((opt) => {
                    const active = settingsDraft.font_size === opt.value;
                    return (
                      <button
                        key={opt.value}
                        type="button"
                        onClick={() => setSettingsDraft((d) => ({ ...d, font_size: opt.value }))}
                        className={`py-2 px-3 rounded-xl border font-semibold transition ${
                          active
                            ? 'bg-blue-50 border-blue-500 text-blue-700 ring-1 ring-blue-500/30'
                            : 'bg-slate-50 border-slate-200 text-slate-600 hover:border-blue-300'
                        }`}
                      >
                        {opt.label}
                      </button>
                    );
                  })}
                </div>
              </div>

              {/* 4. Language Selector */}
              <div className="space-y-1.5">
                <label className="flex items-center gap-1.5 font-semibold text-slate-600">
                  <Globe className="w-3.5 h-3.5 text-emerald-500" />
                  {t('languageLabel')}
                </label>
                <select
                  value={settingsDraft.language}
                  onChange={(e) => setSettingsDraft((d) => ({ ...d, language: e.target.value }))}
                  className="w-full rounded-xl border border-slate-300 px-3 py-2 text-xs"
                >
                  {LANGUAGE_OPTIONS.map((lang) => (
                    <option key={lang.value} value={lang.value}>
                      {lang.native} ({lang.label})
                    </option>
                  ))}
                </select>
              </div>

              <div className="flex items-center justify-end gap-2 pt-3 border-t border-slate-100">
                <button
                  type="button"
                  disabled={savingPrefs}
                  onClick={() => setSettingsModalOpen(false)}
                  className="px-4 py-2 rounded-xl border border-slate-300 font-semibold text-slate-700 hover:bg-slate-50"
                >
                  {t('cancel')}
                </button>
                <button
                  type="submit"
                  disabled={savingPrefs}
                  className="px-4 py-2 rounded-xl bg-blue-600 hover:bg-blue-700 disabled:opacity-50 text-white font-semibold"
                >
                  {savingPrefs ? 'Saving...' : t('savePrefs')}
                </button>
              </div>
            </div>
          </form>
        </div>
      )}
    </div>
  );
}