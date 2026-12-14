export type SupportedReportLang = "en" | "hi" | "te" | "ta" | "kn" | "ml";

export interface ReportUiStrings {
  notAvailable: string;
  section1Kicker: string;
  facility: string;
  date: string;
  verifiedBadge: string;
  actionNeededBadge: string;
  requiresVerificationBadge: string;
  policyLabel: string;
  policyBodyBefore: string;
  policyBodyAfter: string;
  extractedBadge: string;
  aiEduBadge: string;
  paramContextBadge: string;
  infoOnlyBadge: string;
  loadingLabel: string;
  sec2Fields: {
    patientName: string;
    age: string;
    sex: string;
    patientId: string;
    facility: string;
    doctorName: string;
    sampleDate: string;
    reportDate: string;
    specimenType: string;
    clinicalHistory: string;
  };
  sec3Table: {
    parameter: string;
    observedValue: string;
    unit: string;
    referenceRange: string;
    status: string;
    notAvailableShort: string;
    noRangePrinted: string;
  };
  sec4: {
    executiveSummary: string;
    keyObservations: string;
    detailedNarrativeToggle: string;
    whatMeansForYou: string;
    terminologyTitle: string;
  };
  sec5: {
    whatItMeasures: string;
    clinicalContext: string;
    limitation: string;
    docObservations: string;
    noQuantitativeParams: string;
  };
  sec6: {
    suggestedSpecialty: string;
    nextSteps: string;
    questionsForDoctor: string;
  };
  sec7: {
    urgentNote: string;
    noUrgentFlags: string;
  };
  sec8: {
    pagesProcessed: string;
    verificationStatus: string;
    confidenceAccuracy: string;
    uncertainFields: string;
    viewTranslatedRaw: string;
    viewOriginalRaw: string;
    translatedNotice: string;
  };
  disclaimerTitle: string;
}

const EN_UI: ReportUiStrings = {
  notAvailable: "Not available in the uploaded report.",
  section1Kicker: "Section 1 • Document Overview",
  facility: "Facility",
  date: "Date",
  verifiedBadge: "Extraction Verified",
  actionNeededBadge: "Unreadable / Action Needed",
  requiresVerificationBadge: "Requires Verification",
  policyLabel: "Evidence-Grounded Report Policy:",
  policyBodyBefore:
    "Values below are extracted strictly from your uploaded document. Unprinted reference ranges or missing patient metadata are explicitly labeled",
  policyBodyAfter: "and are never guessed.",
  extractedBadge: "Extracted from Document",
  aiEduBadge: "AI Educational Explanation",
  paramContextBadge: "Parameter-by-Parameter Context",
  infoOnlyBadge: "Informational Guidance Only — Not Prescriptive",
  loadingLabel: "Translating & loading report analysis...",
  sec2Fields: {
    patientName: "Patient Name",
    age: "Age",
    sex: "Sex / Gender",
    patientId: "Patient / Report ID",
    facility: "Hospital / Lab Name",
    doctorName: "Doctor Name",
    sampleDate: "Sample Collection Date",
    reportDate: "Report Date",
    specimenType: "Specimen Type",
    clinicalHistory: "Clinical History / Indication:",
  },
  sec3Table: {
    parameter: "Parameter",
    observedValue: "Observed Value",
    unit: "Unit",
    referenceRange: "Reference Range",
    status: "Status",
    notAvailableShort: "Not available",
    noRangePrinted: "Not available in uploaded report",
  },
  sec4: {
    executiveSummary: "Executive Summary",
    keyObservations: "Key Observations from Extracted Values",
    detailedNarrativeToggle:
      "Detailed Text-Based Explanation (Section-by-Section Narrative)",
    whatMeansForYou: "What This Report Means for You",
    terminologyTitle: "Medical Terminology Explained",
  },
  sec5: {
    whatItMeasures: "What it measures:",
    clinicalContext: "Educational context:",
    limitation: "Important limitation:",
    docObservations: "Document-Level Observations",
    noQuantitativeParams:
      "No quantitative laboratory parameters were extracted for per-parameter breakdown.",
  },
  sec6: {
    suggestedSpecialty: "Suggested Medical Specialty for Review:",
    nextSteps: "Suggested Non-Prescriptive Next Steps",
    questionsForDoctor: "Questions to Ask Your Doctor",
  },
  sec7: {
    urgentNote: "Urgent Follow-Up Note",
    noUrgentFlags:
      "No urgent flags or illegible extraction ambiguities were detected; share the full report with your clinician during follow-up.",
  },
  sec8: {
    pagesProcessed: "Pages Processed",
    verificationStatus: "Verification Status",
    confidenceAccuracy: "Confidence / Accuracy",
    uncertainFields: "Uncertain Fields",
    viewTranslatedRaw: "View Translated Extracted Report Text",
    viewOriginalRaw: "View Raw Extracted Document Text",
    translatedNotice:
      "Translated summary and labels shown while original lab numbers, units, and test codes remain intact.",
  },
  disclaimerTitle: "Medical Disclaimer",
};

const REPORT_UI_BY_LANG: Record<string, ReportUiStrings> = {
  en: EN_UI,
  hi: {
    notAvailable: "अपलोड की गई रिपोर्ट में उपलब्ध नहीं है।",
    section1Kicker: "अनुभाग 1 • दस्तावेज़ का सारांश",
    facility: "संस्थान / लैब",
    date: "दिनांक",
    verifiedBadge: "निष्कर्षण सत्यापित",
    actionNeededBadge: "अपठनीय / कार्रवाई आवश्यक",
    requiresVerificationBadge: "सत्यापन आवश्यक",
    policyLabel: "साक्ष्य-आधारित रिपोर्ट नीति:",
    policyBodyBefore:
      "नीचे दिए गए मान केवल आपके अपलोड किए गए दस्तावेज़ से निकाले गए हैं। अनुपस्थित संदर्भ सीमाएं या रोगी विवरण स्पष्ट रूप से",
    policyBodyAfter: "चिह्नित हैं और इनका कभी अनुमान नहीं लगाया जाता।",
    extractedBadge: "दस्तावेज़ से निकाला गया",
    aiEduBadge: "AI शैक्षिक व्याख्या",
    paramContextBadge: "मापदंड-दर-मापदंड विवरण",
    infoOnlyBadge: "केवल सूचनात्मक मार्गदर्शन — नुस्खा नहीं",
    loadingLabel: "हिन्दी में रिपोर्ट अनुवादित की जा रही है...",
    sec2Fields: {
      patientName: "रोगी का नाम",
      age: "आयु",
      sex: "लिंग",
      patientId: "रोगी / रिपोर्ट आईडी",
      facility: "अस्पताल / लैब का नाम",
      doctorName: "डॉक्टर का नाम",
      sampleDate: "सैंपल संग्रह दिनांक",
      reportDate: "रिपोर्ट दिनांक",
      specimenType: "नमूने का प्रकार",
      clinicalHistory: "चिकित्सा इतिहास / संकेत:",
    },
    sec3Table: {
      parameter: "मापदंड",
      observedValue: "प्राप्त मान",
      unit: "इकाई",
      referenceRange: "संदर्भ सीमा",
      status: "स्थिति",
      notAvailableShort: "उपलब्ध नहीं",
      noRangePrinted: "रिपोर्ट में मुद्रित नहीं",
    },
    sec4: {
      executiveSummary: "मुख्य सारांश",
      keyObservations: "निकाले गए मानों के प्रमुख निष्कर्ष",
      detailedNarrativeToggle: "विस्तृत पाठ-आधारित व्याख्या (अनुभाग-वार विवरण)",
      whatMeansForYou: "यह रिपोर्ट आपके लिए क्या दर्शाती है",
      terminologyTitle: "चिकित्सा शब्दावली का सरल अर्थ",
    },
    sec5: {
      whatItMeasures: "यह क्या मापता है:",
      clinicalContext: "चिकित्सीय संदर्भ:",
      limitation: "महत्वपूर्ण सीमा:",
      docObservations: "दस्तावेज़-स्तरीय अवलोकन",
      noQuantitativeParams:
        "प्रत्येक मापदंड के विवरण के लिए कोई संख्यात्मक लैब डेटा नहीं मिला।",
    },
    sec6: {
      suggestedSpecialty: "परामर्श के लिए उपयुक्त चिकित्सा विशेषज्ञ:",
      nextSteps: "अगले सूचनात्मक कदम",
      questionsForDoctor: "अपने डॉक्टर से पूछने के लिए प्रश्न",
    },
    sec7: {
      urgentNote: "तत्काल अनुवर्ती सूचना",
      noUrgentFlags:
        "कोई तत्काल चेतावनी या अस्पष्ट प्रविष्टि नहीं मिली; फॉलो-अप के दौरान पूरी रिपोर्ट डॉक्टर के साथ साझा करें।",
    },
    sec8: {
      pagesProcessed: "संसाधित पृष्ठ",
      verificationStatus: "सत्यापन स्थिति",
      confidenceAccuracy: "सटीकता स्कोर",
      uncertainFields: "अनिश्चित प्रविष्टियाँ",
      viewTranslatedRaw: "अनुवादित निकाला गया रिपोर्ट पाठ देखें (हिन्दी)",
      viewOriginalRaw: "मूल निकाला गया अंग्रेज़ी पाठ देखें",
      translatedNotice:
        "रिपोर्ट के शीर्षक और सारांश हिन्दी में दिखाए गए हैं; मूल संख्याएं और इकाइयाँ अपरिवर्तित हैं।",
    },
    disclaimerTitle: "चिकित्सा अस्वीकरण",
  },
  te: {
    notAvailable: "అప్‌లోడ్ చేసిన నివేదికలో అందుబాటులో లేదు.",
    section1Kicker: "విభాగం 1 • నివేదిక సారాంశం",
    facility: "ఆసుపత్రి / ల్యాబ్",
    date: "తేదీ",
    verifiedBadge: "సేకరణ ధృవీకరించబడింది",
    actionNeededBadge: "చదవలేనిది / చర్య అవసరం",
    requiresVerificationBadge: "ధృవీకరణ అవసరం",
    policyLabel: "ఆధార-సహిత నివేదిక విధానం:",
    policyBodyBefore:
      "దిగువ విలువలు మీ అప్‌లోడ్ చేసిన పత్రం నుండి మాత్రమే సేకరించబడ్డాయి. ముద్రించని రిఫరెన్స్ పరిధులు లేదా లేని రోగి వివరాలు",
    policyBodyAfter: "అని స్పష్టంగా చూపబడతాయి మరియు ఎప్పుడూ ఊహించబడవు.",
    extractedBadge: "నివేదిక నుండి సేకరించబడింది",
    aiEduBadge: "AI అవగాహన వివరణ",
    paramContextBadge: "ప్రతి పరీక్ష వివరణ",
    infoOnlyBadge: "సమాచారం కోసం మాత్రమే — చికిత్స ఆదేశం కాదు",
    loadingLabel: "తెలుగులో నివేదిక అనువదించబడుతోంది...",
    sec2Fields: {
      patientName: "రోగి పేరు",
      age: "వయస్సు",
      sex: "లింగం",
      patientId: "రోగి / నివేదిక ID",
      facility: "ఆసుపత్రి / ల్యాబ్ పేరు",
      doctorName: "డాక్టర్ పేరు",
      sampleDate: "నమూనా సేకరణ తేదీ",
      reportDate: "నివేదిక తేదీ",
      specimenType: "నమూనా రకం",
      clinicalHistory: "క్లినికల్ చరిత్ర / సూచన:",
    },
    sec3Table: {
      parameter: "పరీక్షా ప్రమాణం",
      observedValue: "నమోదైన విలువ",
      unit: "యూనిట్",
      referenceRange: "రిఫరెన్స్ పరిధి",
      status: "స్థితి",
      notAvailableShort: "అందుబాటులో లేదు",
      noRangePrinted: "నివేదికలో ముద్రించబడలేదు",
    },
    sec4: {
      executiveSummary: "ప్రధాన సారాంశం",
      keyObservations: "సేకరించిన విలువల ముఖ్య పరిశీలనలు",
      detailedNarrativeToggle: "వివరణాత్మక పాఠ్య వివరణ (విభాగాల వారీగా)",
      whatMeansForYou: "ఈ నివేదిక మీ కోసం ఏమి తెలియజేస్తుంది",
      terminologyTitle: "వైద్య పదాల సరళ వివరణ",
    },
    sec5: {
      whatItMeasures: "ఇది ఏమి కొలుస్తుంది:",
      clinicalContext: "వైద్య సందర్భం:",
      limitation: "ముఖ్య పరిమితి:",
      docObservations: "నివేదిక-స్థాయి పరిశీలనలు",
      noQuantitativeParams:
        "ప్రతి పరీక్ష వివరణ కోసం సంఖ్యాత్మక ల్యాబ్ విలువలు లభించలేదు.",
    },
    sec6: {
      suggestedSpecialty: "సమీక్ష కోసం సూచించిన వైద్య నిపుణుడు:",
      nextSteps: "సూచించిన తదుపరి చర్యలు (సమాచారం మాత్రమే)",
      questionsForDoctor: "మీ డాక్టర్‌ను అడగవలసిన ప్రశ్నలు",
    },
    sec7: {
      urgentNote: "తక్షణ ఫాలో-అప్ గమనిక",
      noUrgentFlags:
        "తక్షణ హెచ్చరికలు లేదా అస్పష్టమైన విలువలు గుర్తించబడలేదు; ఫాలో-అప్ సమయంలో పూర్తి నివేదికను డాక్టర్‌తో పంచుకోండి.",
    },
    sec8: {
      pagesProcessed: "ప్రాసెస్ చేసిన పేజీలు",
      verificationStatus: "ధృవీకరణ స్థితి",
      confidenceAccuracy: "ఖచ్చితత్వ స్కోరు",
      uncertainFields: "అస్పష్ట అంశాలు",
      viewTranslatedRaw: "అనువదించిన నివేదిక పాఠ్యాన్ని చూడండి (తెలుగు)",
      viewOriginalRaw: "అసలు సేకరించిన ఆంగ్ల పాఠ్యాన్ని చూడండి",
      translatedNotice:
        "సారాంశం మరియు శీర్షికలు తెలుగులో చూపబడ్డాయి; అసలు సంఖ్యలు మరియు యూనిట్లు మార్చబడలేదు.",
    },
    disclaimerTitle: "వైద్య గమనిక",
  },
  ta: {
    notAvailable: "பதிவேற்றப்பட்ட அறிக்கையில் கிடைக்கவில்லை.",
    section1Kicker: "பிரிவு 1 • ஆவண மேலோட்டம்",
    facility: "மருத்துவமனை / ஆய்வகம்",
    date: "தேதி",
    verifiedBadge: "பிரித்தெடுத்தல் சரிபார்க்கப்பட்டது",
    actionNeededBadge: "படிக்க முடியாதது / நடவடிக்கை தேவை",
    requiresVerificationBadge: "சரிபார்ப்பு தேவை",
    policyLabel: "ஆதார-அடிப்படையிலான அறிக்கை கொள்கை:",
    policyBodyBefore:
      "கீழே உள்ள மதிப்புகள் உங்கள் பதிவேற்றப்பட்ட ஆவணத்திலிருந்து மட்டுமே எடுக்கப்பட்டவை. அச்சிடப்படாத வரம்புகள் அல்லது இல்லாத தகவல்கள்",
    policyBodyAfter: "எனக் குறிக்கப்பட்டுள்ளன, ஒருபோதும் யூகிக்கப்படாது.",
    extractedBadge: "ஆவணத்திலிருந்து எடுக்கப்பட்டது",
    aiEduBadge: "AI கல்வி விளக்கம்",
    paramContextBadge: "அளவுரு வாரியான விவரம்",
    infoOnlyBadge: "தகவல் வழிகாட்டுதல் மட்டுமே — மருந்துச் சீட்டு அல்ல",
    loadingLabel: "தமிழில் அறிக்கை மொழிபெயர்க்கப்படுகிறது...",
    sec2Fields: {
      patientName: "நோயாளியின் பெயர்",
      age: "வயது",
      sex: "பாலினம்",
      patientId: "நோயாளி / அறிக்கை ID",
      facility: "மருத்துவமனை / ஆய்வகப் பெயர்",
      doctorName: "மருத்துவர் பெயர்",
      sampleDate: "மாதிரி சேகரிப்பு தேதி",
      reportDate: "அறிக்கை தேதி",
      specimenType: "மாதிரி வகை",
      clinicalHistory: "மருத்துவ வரலாறு / குறிப்பு:",
    },
    sec3Table: {
      parameter: "அளவுரு",
      observedValue: "கண்டறியப்பட்ட மதிப்பு",
      unit: "அலகு",
      referenceRange: "குறிப்பு வரம்பு",
      status: "நிலை",
      notAvailableShort: "கிடைக்கவில்லை",
      noRangePrinted: "அறிக்கையில் அச்சிடப்படவில்லை",
    },
    sec4: {
      executiveSummary: "முக்கியச் சுருக்கம்",
      keyObservations: "பிரித்தெடுக்கப்பட்ட மதிப்புகளின் முக்கிய அவதானிப்புகள்",
      detailedNarrativeToggle: "விரிவான உரை விளக்கம் (பிரிவு வாரியாக)",
      whatMeansForYou: "இந்த அறிக்கை உங்களுக்கு என்ன தெரிவிக்கிறது",
      terminologyTitle: "மருத்துவச் சொற்களின் எளிய விளக்கம்",
    },
    sec5: {
      whatItMeasures: "இது எதை அளவிடுகிறது:",
      clinicalContext: "மருத்துவச் சூழல்:",
      limitation: "முக்கிய வரம்பு:",
      docObservations: "ஆவண-நிலை அவதானிப்புகள்",
      noQuantitativeParams:
        "அளவுரு வாரியான விளக்கத்திற்கு எண் ஆய்வக மதிப்புகள் கிடைக்கவில்லை.",
    },
    sec6: {
      suggestedSpecialty: "மதிப்பாய்வுக்கு பரிந்துரைக்கப்பட்ட மருத்துவ நிபுணர்:",
      nextSteps: "பரிந்துரைக்கப்பட்ட அடுத்த படிகள் (தகவலுக்கு மட்டுமே)",
      questionsForDoctor: "உங்கள் மருத்துவரிடம் கேட்க வேண்டிய கேள்விகள்",
    },
    sec7: {
      urgentNote: "அவசர தொடர் குறிப்பு",
      noUrgentFlags:
        "அவசர எச்சரிக்கைகள் அல்லது தெளிவற்ற பதிவுகள் எதுவும் கண்டறியப்படவில்லை; மருத்துவரிடம் முழு அறிக்கையைக் காட்டவும்.",
    },
    sec8: {
      pagesProcessed: "செயலாக்கப்பட்ட பக்கங்கள்",
      verificationStatus: "சரிபார்ப்பு நிலை",
      confidenceAccuracy: "துல்லிய மதிப்பெண்",
      uncertainFields: "தெளிவற்ற புலங்கள்",
      viewTranslatedRaw: "மொழிபெயர்க்கப்பட்ட அறிக்கை உரையைக் காண்க (தமிழ்)",
      viewOriginalRaw: "அசல் ஆங்கில உரையைக் காண்க",
      translatedNotice:
        "தலைப்புகள் மற்றும் சுருக்கம் தமிழில் காட்டப்பட்டுள்ளன; அசல் எண்கள் மற்றும் அலகுகள் மாற்றப்படவில்லை.",
    },
    disclaimerTitle: "மருத்துவ மறுப்புரை",
  },
};

export function getReportUiStrings(lang?: string): ReportUiStrings {
  const code = (lang || "en").trim().toLowerCase().slice(0, 2);
  return REPORT_UI_BY_LANG[code] || EN_UI;
}

const BADGE_LABELS_BY_LANG: Record<
  string,
  Record<
    "critical" | "high" | "low" | "abnormal" | "verification" | "normal" | "unspecified",
    string
  >
> = {
  en: {
    critical: "Critical — Review Urgently",
    high: "Above Reference",
    low: "Below Reference",
    abnormal: "Outside Reference",
    verification: "Requires Verification",
    normal: "Within Reference",
    unspecified: "Range Not Specified",
  },
  hi: {
    critical: "गंभीर — तुरंत दिखाएं",
    high: "सामान्य से अधिक",
    low: "सामान्य से कम",
    abnormal: "सीमा से बाहर",
    verification: "सत्यापन आवश्यक",
    normal: "सामान्य सीमा में",
    unspecified: "सीमा उल्लेखित नहीं",
  },
  te: {
    critical: "అత్యవసరం — వెంటనే చూపించండి",
    high: "సాధారణం కంటే ఎక్కువ",
    low: "సాధారణం కంటే తక్కువ",
    abnormal: "పరిధి వెలుపల",
    verification: "ధృవీకరణ అవసరం",
    normal: "సాధారణ పరిధిలో ఉంది",
    unspecified: "పరిధి పేర్కొనబడలేదు",
  },
  ta: {
    critical: "அவசரம் — உடனே சரிபார்க்கவும்",
    high: "வரம்பிற்கு மேல்",
    low: "வரம்பிற்கு கீழ்",
    abnormal: "வரம்பிற்கு வெளியே",
    verification: "சரிபார்ப்பு தேவை",
    normal: "இயல்பு வரம்பிற்குள்",
    unspecified: "வரம்பு குறிப்பிடப்படவில்லை",
  },
};

export function formatLocalizedStatusBadge(
  status?: string,
  flag?: string,
  lang: string = "en"
): { label: string; cls: string } {
  const code = (lang || "en").trim().toLowerCase().slice(0, 2);
  const labels = BADGE_LABELS_BY_LANG[code] || BADGE_LABELS_BY_LANG.en;
  const s = `${status || ""} ${flag || ""}`.toLowerCase();

  if (s.includes("critical")) {
    return { label: labels.critical, cls: "bg-rose-50 text-rose-700 border-rose-200" };
  }
  if (
    s.includes("verification") ||
    s.includes("ambiguous") ||
    s.includes("needs_review") ||
    s.includes("सत्यापन") ||
    s.includes("ధృవీకరణ") ||
    s.includes("சரிபார்ப்பு")
  ) {
    return {
      label: labels.verification,
      cls: "bg-orange-50 text-orange-800 border-orange-200",
    };
  }
  if (
    s.includes("high") ||
    s.includes("above") ||
    s.includes("उच्च") ||
    s.includes("अधिक") ||
    s.includes("అధిక") ||
    s.includes("ఎక్కువ") ||
    s.includes("அதிகம்")
  ) {
    return { label: labels.high, cls: "bg-amber-50 text-amber-800 border-amber-200" };
  }
  if (
    s.includes("low") ||
    s.includes("below") ||
    s.includes("कम") ||
    s.includes("తక్కువ") ||
    s.includes("குறைவு")
  ) {
    return { label: labels.low, cls: "bg-amber-50 text-amber-800 border-amber-200" };
  }
  if (
    s.includes("abnormal") ||
    s.includes("borderline") ||
    s.includes("outside") ||
    s.includes("असामान्य") ||
    s.includes("అసాధారణ") ||
    s.includes("அசாதாரண")
  ) {
    return { label: labels.abnormal, cls: "bg-amber-50 text-amber-800 border-amber-200" };
  }
  if (
    s.includes("normal") ||
    s.includes("within") ||
    s.includes("सामान्य") ||
    s.includes("సాధారణ") ||
    s.includes("இயல்பு")
  ) {
    return {
      label: labels.normal,
      cls: "bg-emerald-50 text-emerald-800 border-emerald-200",
    };
  }
  return {
    label: labels.unspecified,
    cls: "bg-slate-50 text-slate-600 border-slate-200",
  };
}
