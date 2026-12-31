/**
 * People who filled the public sign-up form. The app owner calls them, then creates the operator
 * in Organizations. Status + call notes are saved on the server.
 */
import { useCallback, useEffect, useMemo, useState } from 'react';
import { Navigate } from 'react-router-dom';
import { useTranslation } from 'react-i18next';
import { UserPlus, Trash2, Phone, MessageCircle, MapPin, Mail, RefreshCw, Globe } from 'lucide-react';
import Button from '@/components/ui/Button';
import PushSwitch from '@/components/PushSwitch';
import DeletionRequests from './DeletionRequests';
import { Card, CardContent } from '@/components/ui/Card';
import {
  signupRequestsApi, SIGNUP_STATUSES, type SignupKind, type SignupRequest, type SignupStatus,
} from '@/api/signupRequests';
import { useAuthStore } from '@/store/useAuthStore';
import { showError, showSuccess } from '@/utils/toast';
import { useLt } from '@/lib/lt';
import { cn } from '@/lib/utils';

const STATUS_STYLE: Record<SignupStatus, string> = {
  new: 'bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-900/30 dark:text-blue-300 dark:border-blue-800',
  contacted: 'bg-amber-50 text-amber-700 border-amber-200 dark:bg-amber-900/30 dark:text-amber-300 dark:border-amber-800',
  joined: 'bg-green-50 text-green-700 border-green-200 dark:bg-green-900/30 dark:text-green-300 dark:border-green-800',
  not_interested: 'bg-gray-100 text-gray-600 border-gray-200 dark:bg-gray-800 dark:text-gray-400 dark:border-gray-700',
};

const LANGUAGE_NAMES: Record<string, string> = {
  en: 'English', ta: 'தமிழ்', hi: 'हिन्दी', te: 'తెలుగు', kn: 'ಕನ್ನಡ', ml: 'മലയാളം',
};

/**
 * First WhatsApp message to someone who signed up, in the language they picked on the form (Tamil if none).
 * WhatsApp only fills the message box when the link carries ?text=...
 */
// First WhatsApp to a new sign-up: warm welcome, what LCO Desk does for them, and a clear next step (a demo call).
const WA_GREETING: Record<string, (name: string, business: string) => string> = {
  ta: (n, b) => `வணக்கம் ${n} 🙏

LCO Desk-க்கு உங்களை அன்புடன் வரவேற்கிறோம்! ${b} பதிவு செய்ததற்கு மிக்க நன்றி.

LCO Desk மூலம் நீங்கள்:
✅ கேபிள் & பிராட்பேண்ட் வசூலை மொபைலிலேயே செய்து, உடனே ரசீது கொடுக்கலாம்
✅ QR ஸ்டிக்கர் மூலம் வாடிக்கையாளர்கள் ஆன்லைனில் செலுத்தலாம் - பணம் நேரடியாக உங்கள் வங்கிக்கு
✅ வசூல் ஊழியர்களையும் ரொக்கத்தையும் கண்காணிக்கலாம், தினமும் இரவு கணக்கு சுருக்கம் பெறலாம்
✅ வாடிக்கையாளர்களுக்கு தானியங்கி நினைவூட்டல்கள் அனுப்பலாம்

15 நிமிட டெமோ காட்டலாமா? இன்று அல்லது நாளை உங்களுக்கு வசதியான நேரத்தைச் சொல்லுங்கள்.

- LCO Desk குழு
lcodesk.in`,
  en: (n, b) => `Hello ${n} 🙏

Welcome to LCO Desk! Thank you for registering ${b}.

With LCO Desk you can:
✅ Collect cable & broadband payments on your phone and give receipts instantly
✅ Let customers pay online with a QR sticker - money goes straight to your bank
✅ Track your collection staff and cash, with a day summary every night
✅ Send automatic reminders to your customers

Can we show you a 15-minute demo? Please tell us a convenient time today or tomorrow.

- Team LCO Desk
lcodesk.in`,
  hi: (n, b) => `नमस्ते ${n} 🙏

LCO Desk में आपका स्वागत है! ${b} का रजिस्ट्रेशन करने के लिए धन्यवाद।

LCO Desk से आप:
✅ केबल और ब्रॉडबैंड का कलेक्शन मोबाइल पर करें और तुरंत रसीद दें
✅ ग्राहक QR स्टिकर से ऑनलाइन भुगतान करें - पैसा सीधे आपके बैंक में
✅ कलेक्शन स्टाफ और कैश पर नज़र रखें, हर रात दिन का सारांश पाएं
✅ ग्राहकों को अपने-आप रिमाइंडर भेजें

क्या हम आपको 15 मिनट का डेमो दिखा सकते हैं? आज या कल आपके लिए सुविधाजनक समय बताइए।

- टीम LCO Desk
lcodesk.in`,
  te: (n, b) => `నమస్కారం ${n} 🙏

LCO Desk కు స్వాగతం! ${b} నమోదు చేసినందుకు ధన్యవాదాలు.

LCO Desk తో మీరు:
✅ కేబుల్ & బ్రాడ్‌బ్యాండ్ వసూళ్లు మొబైల్‌లోనే చేసి, వెంటనే రసీదు ఇవ్వవచ్చు
✅ కస్టమర్లు QR స్టిక్కర్‌తో ఆన్‌లైన్‌లో చెల్లించవచ్చు - డబ్బు నేరుగా మీ బ్యాంక్‌కు
✅ వసూలు సిబ్బంది, నగదును ట్రాక్ చేయవచ్చు, ప్రతి రాత్రి రోజు సారాంశం పొందవచ్చు
✅ కస్టమర్లకు ఆటోమేటిక్ రిమైండర్లు పంపవచ్చు

15 నిమిషాల డెమో చూపించమంటారా? ఈరోజు లేదా రేపు మీకు అనుకూలమైన సమయం చెప్పండి.

- టీమ్ LCO Desk
lcodesk.in`,
  kn: (n, b) => `ನಮಸ್ಕಾರ ${n} 🙏

LCO Desk ಗೆ ಸ್ವಾಗತ! ${b} ನೋಂದಾಯಿಸಿದ್ದಕ್ಕೆ ಧನ್ಯವಾದಗಳು.

LCO Desk ನಿಂದ ನೀವು:
✅ ಕೇಬಲ್ & ಬ್ರಾಡ್‌ಬ್ಯಾಂಡ್ ವಸೂಲಿಯನ್ನು ಮೊಬೈಲ್‌ನಲ್ಲೇ ಮಾಡಿ, ತಕ್ಷಣ ರಸೀದಿ ನೀಡಬಹುದು
✅ ಗ್ರಾಹಕರು QR ಸ್ಟಿಕ್ಕರ್ ಮೂಲಕ ಆನ್‌ಲೈನ್‌ನಲ್ಲಿ ಪಾವತಿಸಬಹುದು - ಹಣ ನೇರವಾಗಿ ನಿಮ್ಮ ಬ್ಯಾಂಕ್‌ಗೆ
✅ ವಸೂಲಿ ಸಿಬ್ಬಂದಿ ಮತ್ತು ನಗದನ್ನು ಗಮನಿಸಬಹುದು, ಪ್ರತಿ ರಾತ್ರಿ ದಿನದ ಸಾರಾಂಶ ಪಡೆಯಬಹುದು
✅ ಗ್ರಾಹಕರಿಗೆ ಸ್ವಯಂಚಾಲಿತ ಜ್ಞಾಪನೆಗಳನ್ನು ಕಳುಹಿಸಬಹುದು

15 ನಿಮಿಷದ ಡೆಮೊ ತೋರಿಸಬಹುದೇ? ಇಂದು ಅಥವಾ ನಾಳೆ ನಿಮಗೆ ಅನುಕೂಲವಾದ ಸಮಯ ತಿಳಿಸಿ.

- ತಂಡ LCO Desk
lcodesk.in`,
  ml: (n, b) => `നമസ്കാരം ${n} 🙏

LCO Desk-ലേക്ക് സ്വാഗതം! ${b} രജിസ്റ്റർ ചെയ്തതിന് നന്ദി.

LCO Desk ഉപയോഗിച്ച് നിങ്ങൾക്ക്:
✅ കേബിൾ & ബ്രോഡ്ബാൻഡ് കളക്ഷൻ മൊബൈലിൽ തന്നെ ചെയ്ത് ഉടൻ രസീത് നൽകാം
✅ ഉപഭോക്താക്കൾക്ക് QR സ്റ്റിക്കർ വഴി ഓൺലൈനായി അടയ്ക്കാം - പണം നേരെ നിങ്ങളുടെ ബാങ്കിലേക്ക്
✅ കളക്ഷൻ ജീവനക്കാരെയും പണത്തെയും ട്രാക്ക് ചെയ്യാം, എല്ലാ രാത്രിയും ദിവസ സംഗ്രഹം ലഭിക്കും
✅ ഉപഭോക്താക്കൾക്ക് ഓട്ടോമാറ്റിക് ഓർമ്മപ്പെടുത്തലുകൾ അയയ്ക്കാം

15 മിനിറ്റ് ഡെമോ കാണിക്കട്ടെ? ഇന്നോ നാളെയോ നിങ്ങൾക്ക് സൗകര്യമുള്ള സമയം അറിയിക്കുക.

- ടീം LCO Desk
lcodesk.in`,
};

// First WhatsApp to someone who asked for a website / app quote (services page).
const WA_WEBSITE: Record<string, (name: string, business: string) => string> = {
  ta: (n, b) => `வணக்கம் ${n} 🙏\n\n${b} இணையதளக் கோரிக்கைக்கு நன்றி. உங்கள் தேவைகளைப் புரிந்துகொண்டு விலை மதிப்பீடு அனுப்புகிறோம்.\n\nஇன்று 10 நிமிடம் பேசலாமா? உங்களுக்கு வசதியான நேரத்தைச் சொல்லுங்கள்.\n\n- LCO Desk குழு\nlcodesk.in`,
  en: (n, b) => `Hello ${n} 🙏\n\nThank you for your website request for ${b}. We will understand what you need and send you a quote.\n\nCan we talk for 10 minutes today? Please tell us a convenient time.\n\n- Team LCO Desk\nlcodesk.in`,
  hi: (n, b) => `नमस्ते ${n} 🙏\n\n${b} की वेबसाइट रिक्वेस्ट के लिए धन्यवाद। आपकी ज़रूरत समझकर हम आपको कोटेशन भेजेंगे।\n\nक्या आज 10 मिनट बात कर सकते हैं? सुविधाजनक समय बताइए।\n\n- टीम LCO Desk\nlcodesk.in`,
  te: (n, b) => `నమస్కారం ${n} 🙏\n\n${b} వెబ్‌సైట్ అభ్యర్థనకు ధన్యవాదాలు. మీ అవసరం తెలుసుకుని కోట్ పంపుతాం.\n\nఈరోజు 10 నిమిషాలు మాట్లాడగలమా? మీకు అనుకూలమైన సమయం చెప్పండి.\n\n- టీమ్ LCO Desk\nlcodesk.in`,
  kn: (n, b) => `ನಮಸ್ಕಾರ ${n} 🙏\n\n${b} ವೆಬ್‌ಸೈಟ್ ವಿನಂತಿಗೆ ಧನ್ಯವಾದಗಳು. ನಿಮ್ಮ ಅಗತ್ಯ ತಿಳಿದು ಕೊಟೇಶನ್ ಕಳುಹಿಸುತ್ತೇವೆ.\n\nಇಂದು 10 ನಿಮಿಷ ಮಾತನಾಡಬಹುದೇ? ಅನುಕೂಲವಾದ ಸಮಯ ತಿಳಿಸಿ.\n\n- ತಂಡ LCO Desk\nlcodesk.in`,
  ml: (n, b) => `നമസ്കാരം ${n} 🙏\n\n${b} വെബ്സൈറ്റ് അഭ്യർത്ഥനയ്ക്ക് നന്ദി. നിങ്ങളുടെ ആവശ്യം മനസ്സിലാക്കി ക്വട്ടേഷൻ അയയ്ക്കാം.\n\nഇന്ന് 10 മിനിറ്റ് സംസാരിക്കാമോ? സൗകര്യമുള്ള സമയം അറിയിക്കുക.\n\n- ടീം LCO Desk\nlcodesk.in`,
};

function whatsappLink(mobile: string, name: string, business: string, language?: string | null, kind: SignupKind = 'lco_desk') {
  const texts = kind === 'website' ? WA_WEBSITE : WA_GREETING;
  const greet = texts[language && texts[language] ? language : 'ta'];
  const text = greet(name.trim() || business.trim(), business.trim() || name.trim());
  return `https://wa.me/91${mobile}?text=${encodeURIComponent(text)}`;
}

export default function SignupRequests() {
  const tr = useLt();
  const { t } = useTranslation();
  const { hasSAPermission } = useAuthStore();
  const allowed = hasSAPermission('sa_signup_requests');
  const [rows, setRows] = useState<SignupRequest[]>([]);
  const [loading, setLoading] = useState(true);
  const [filter, setFilter] = useState<SignupStatus | 'all'>('all');
  const [kind, setKind] = useState<SignupKind>('lco_desk');
  const [notes, setNotes] = useState<Record<number, string>>({});

  const statusLabel = (s: SignupStatus) => ({
    new: tr('New'), contacted: tr('Contacted'), joined: tr('Joined'), not_interested: tr('Not interested'),
  })[s];
  const serviceLabel = (s: string) => ({ cable: tr('Cable TV'), internet: tr('Internet'), both: tr('Cable TV + Internet') } as Record<string, string>)[s] ?? s;
  const sizeLabel = (s: string) => ({
    under_500: tr('Under 500 customers'), '500_2000': tr('500 - 2,000 customers'),
    '2000_5000': tr('2,000 - 5,000 customers'), over_5000: tr('Over 5,000 customers'),
  } as Record<string, string>)[s] ?? '';

  const load = useCallback(async () => {
    setLoading(true);
    try {
      const data = await signupRequestsApi.getAll();
      setRows(data);
      setNotes(Object.fromEntries(data.map((r) => [r.id, r.notes])));
    } catch (e) {
      showError(e instanceof Error ? e.message : tr('Could not load sign-ups'));
    } finally {
      setLoading(false);
    }
  }, [tr]);

  useEffect(() => { if (allowed) load(); }, [allowed, load]);

  const ofKind = useMemo(() => rows.filter((r) => r.kind === kind), [rows, kind]);
  const newByKind = useMemo(() => ({
    lco_desk: rows.filter((r) => r.kind === 'lco_desk' && r.status === 'new').length,
    website: rows.filter((r) => r.kind === 'website' && r.status === 'new').length,
  }), [rows]);
  const counts = useMemo(() => {
    const c: Record<string, number> = { all: ofKind.length };
    for (const s of SIGNUP_STATUSES) c[s] = ofKind.filter((r) => r.status === s).length;
    return c;
  }, [ofKind]);
  const visible = filter === 'all' ? ofKind : ofKind.filter((r) => r.status === filter);
  const websiteTypeLabel = (s: string) => ({ revamp: tr('Revamp existing website'), new: tr('New website'), app: tr('Mobile app') } as Record<string, string>)[s] ?? s;
  const needLabel = (s: string) => ({
    design: tr('New look and design'), mobile: tr('Faster and mobile-friendly'), payments: tr('Online payments'),
    app: tr('Mobile app'), pages: tr('More pages'), seo: tr('Show up on Google'), language: tr('In my language'),
  } as Record<string, string>)[s] ?? s;
  const budgetLabel = (s: string) => ({
    under_15k: tr('Under ₹15,000'), '15k_30k': tr('₹15,000 – ₹30,000'), '30k_75k': tr('₹30,000 – ₹75,000'),
    over_75k: tr('Above ₹75,000'), not_sure: tr('Budget not sure yet'),
  } as Record<string, string>)[s] ?? s;
  const timelineLabel = (s: string) => ({
    asap: tr('As soon as possible'), month: tr('Within a month'), quarter: tr('In 1–3 months'), exploring: tr('Just exploring'),
  } as Record<string, string>)[s] ?? s;
  const siteHref = (u: string) => (/^https?:\/\//i.test(u) ? u : `https://${u}`);

  if (!allowed) return <Navigate to="/superadmin/dashboard" replace />;

  const save = async (row: SignupRequest, changes: { status?: SignupStatus; notes?: string }) => {
    try {
      const updated = await signupRequestsApi.update(row.id, changes);
      setRows((prev) => prev.map((r) => (r.id === row.id ? updated : r)));
      showSuccess(tr('Saved'));
    } catch (e) {
      showError(e instanceof Error ? e.message : tr('Could not save'));
    }
  };

  const remove = async (row: SignupRequest) => {
    if (!window.confirm(tr('Delete this sign-up?'))) return;
    try {
      await signupRequestsApi.delete(row.id);
      setRows((prev) => prev.filter((r) => r.id !== row.id));
      showSuccess(tr('Deleted'));
    } catch (e) {
      showError(e instanceof Error ? e.message : tr('Could not delete'));
    }
  };

  const when = (iso: string) =>
    new Date(iso).toLocaleString('en-IN', { day: '2-digit', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit' });

  return (
    <div className="space-y-4 animate-fade-in">
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-3">
        <div className="min-w-0">
          <h1 className="text-lg sm:text-xl font-bold text-foreground flex items-center gap-2">
            <UserPlus className="w-5 h-5 shrink-0" />
            {t('nav.signupRequests', 'Signup Requests')}
          </h1>
          <p className="text-sm text-muted-foreground mt-1">
            {kind === 'website'
              ? tr('Businesses who asked for a website revamp, new website or app on the services page. Call them and send a quote.')
              : tr('Operators who asked to join from the login page. Call them, then create their account in Organizations.')}
          </p>
        </div>
        <Button variant="outline" onClick={load} disabled={loading} className="shrink-0 w-full sm:w-auto">
          <RefreshCw className={cn('w-4 h-4 mr-2', loading && 'animate-spin')} />
          {tr('Refresh')}
        </Button>
      </div>

      <DeletionRequests />

      <PushSwitch
        className=""
        offLabel={tr('Get a notification on this phone for each new sign-up')}
        onLabel={tr('New sign-up notifications on this phone: On')}
        doneMessage={tr('Done. You will get a notification on this phone for each new sign-up.')}
      />

      <div className="grid grid-cols-2 gap-2 max-w-md" role="tablist" aria-label={tr('Request type')}>
        {(['lco_desk', 'website'] as const).map((k) => (
          <button
            key={k}
            type="button"
            role="tab"
            aria-selected={kind === k}
            onClick={() => { setKind(k); setFilter('all'); }}
            className={cn(
              'h-10 rounded-lg border text-sm font-medium transition-colors',
              kind === k ? 'bg-primary text-primary-foreground border-primary' : 'bg-card text-foreground border-border hover:bg-muted',
            )}
          >
            {k === 'lco_desk' ? tr('LCO Desk sign-ups') : tr('Website requests')}
            {newByKind[k] > 0 && <span className="ml-1.5 inline-flex min-w-5 h-5 px-1 items-center justify-center rounded-full bg-red-500 text-white text-xs">{newByKind[k]}</span>}
          </button>
        ))}
      </div>

      <div className="flex gap-2 overflow-x-auto pb-1 -mx-1 px-1">
        {(['all', ...SIGNUP_STATUSES] as const).map((s) => (
          <button
            key={s}
            type="button"
            onClick={() => setFilter(s)}
            className={cn(
              'shrink-0 px-3 py-1.5 rounded-full text-sm border transition-colors',
              filter === s ? 'bg-primary text-primary-foreground border-primary' : 'bg-card text-foreground border-border hover:bg-muted',
            )}
          >
            {s === 'all' ? tr('All') : statusLabel(s)} ({counts[s] ?? 0})
          </button>
        ))}
      </div>

      {loading ? (
        <p className="text-sm text-muted-foreground text-center py-10">{tr('Loading...')}</p>
      ) : visible.length === 0 ? (
        <Card><CardContent className="py-12 text-center text-sm text-muted-foreground">{kind === 'website' ? tr('No website requests yet.') : tr('No sign-ups yet.')}</CardContent></Card>
      ) : (
        <div className="grid grid-cols-1 xl:grid-cols-2 gap-3">
          {visible.map((r) => {
            const wa = whatsappLink(r.mobile, r.name, r.businessName, r.language, r.kind);
            return (
              <Card key={r.id} className="min-w-0">
                <CardContent className="p-4 space-y-3">
                  <div className="flex items-start justify-between gap-3">
                    <div className="min-w-0">
                      <p className="font-semibold text-foreground truncate">{r.businessName}</p>
                      <p className="text-sm text-muted-foreground truncate">{r.name}</p>
                    </div>
                    <span className={cn('shrink-0 text-xs px-2 py-0.5 rounded-full border', STATUS_STYLE[r.status])}>
                      {statusLabel(r.status)}
                    </span>
                  </div>

                  <div className="text-sm space-y-1">
                    <p className="flex items-center gap-2"><Phone className="w-4 h-4 text-muted-foreground shrink-0" /><span className="font-mono">{r.mobile}</span></p>
                    <p className="flex items-center gap-2"><MapPin className="w-4 h-4 text-muted-foreground shrink-0" /><span className="truncate">{r.city}</span></p>
                    {r.email && <p className="flex items-center gap-2 min-w-0"><Mail className="w-4 h-4 text-muted-foreground shrink-0" /><span className="truncate">{r.email}</span></p>}
                  </div>

                  {r.kind === 'website' && r.siteUrl && (
                    <p className="flex items-center gap-2 text-sm min-w-0">
                      <Globe className="w-4 h-4 text-muted-foreground shrink-0" />
                      <a href={siteHref(r.siteUrl)} target="_blank" rel="noopener noreferrer nofollow" className="truncate text-primary underline">{r.siteUrl}</a>
                    </p>
                  )}
                  {r.kind === 'website' && r.needs.length > 0 && (
                    <div className="flex flex-wrap gap-1.5 text-xs">
                      {r.needs.map((n) => <span key={n} className="px-2 py-0.5 rounded bg-primary/10 text-primary">{needLabel(n)}</span>)}
                    </div>
                  )}

                  <div className="flex flex-wrap gap-1.5 text-xs">
                    {r.kind === 'website' ? (
                      <>
                        {r.websiteType && <span className="px-2 py-0.5 rounded bg-muted font-medium">{websiteTypeLabel(r.websiteType)}</span>}
                        {r.budget && <span className="px-2 py-0.5 rounded bg-muted">{budgetLabel(r.budget)}</span>}
                        {r.timeline && <span className="px-2 py-0.5 rounded bg-muted">{timelineLabel(r.timeline)}</span>}
                      </>
                    ) : (
                      <>
                        <span className="px-2 py-0.5 rounded bg-muted">{serviceLabel(r.service)}</span>
                        {r.customerCount && <span className="px-2 py-0.5 rounded bg-muted">{sizeLabel(r.customerCount)}</span>}
                      </>
                    )}
                    {r.language && <span className="px-2 py-0.5 rounded bg-muted">{LANGUAGE_NAMES[r.language] ?? r.language}</span>}
                    {r.submitCount > 1 && <span className="px-2 py-0.5 rounded bg-muted">{tr('Sent')} ×{r.submitCount}</span>}
                  </div>

                  {r.message && <p className="text-sm bg-muted/50 rounded-lg p-2 whitespace-pre-wrap break-words">{r.message}</p>}

                  <div className="grid grid-cols-2 gap-2">
                    <a href={`tel:+91${r.mobile}`} className="inline-flex items-center justify-center gap-1.5 h-9 rounded-lg bg-primary text-primary-foreground text-sm font-medium">
                      <Phone className="w-4 h-4" />{tr('Call')}
                    </a>
                    <a href={wa} target="_blank" rel="noopener noreferrer" className="inline-flex items-center justify-center gap-1.5 h-9 rounded-lg border border-green-600 text-green-700 dark:text-green-400 text-sm font-medium">
                      <MessageCircle className="w-4 h-4" />{tr('WhatsApp')}
                    </a>
                  </div>

                  <div className="flex flex-col sm:flex-row gap-2">
                    <select
                      value={r.status}
                      onChange={(e) => save(r, { status: e.target.value as SignupStatus })}
                      className="h-9 rounded-lg border border-border bg-background px-2 text-sm sm:w-44"
                      aria-label={tr('Status')}
                    >
                      {SIGNUP_STATUSES.map((s) => <option key={s} value={s}>{statusLabel(s)}</option>)}
                    </select>
                    <input
                      value={notes[r.id] ?? ''}
                      onChange={(e) => setNotes((n) => ({ ...n, [r.id]: e.target.value }))}
                      onBlur={() => { if ((notes[r.id] ?? '') !== r.notes) save(r, { notes: notes[r.id] ?? '' }); }}
                      placeholder={tr('Call notes')}
                      className="h-9 w-full sm:flex-1 min-w-0 rounded-lg border border-border bg-background px-3 text-sm"
                    />
                  </div>

                  <div className="flex items-center justify-between text-xs text-muted-foreground">
                    <span>{when(r.createdAt)}</span>
                    <Button variant="ghost" size="xs" onClick={() => remove(r)} aria-label={tr('Delete')}>
                      <Trash2 className="w-4 h-4 text-red-500" />
                    </Button>
                  </div>
                </CardContent>
              </Card>
            );
          })}
        </div>
      )}
    </div>
  );
}
