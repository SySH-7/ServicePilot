import { BookOpen, MessageSquare, ShieldCheck, Workflow, Wrench } from "lucide-react";

const signals = [
  { label: "客户请求", Icon: MessageSquare, x: 30, y: 103, trace: "M150 123h34l52 48" },
  { label: "知识检索", Icon: BookOpen, x: 485, y: 59, trace: "M485 79h-29l-53 62" },
  { label: "工具调用", Icon: Wrench, x: 48, y: 306, trace: "M168 326h35l55-49" },
  { label: "独立审批", Icon: ShieldCheck, x: 499, y: 286, trace: "M499 306h-41l-46-34" },
];

export function SignInAssistant() {
  return <svg className="sp-auth-art" viewBox="0 0 650 390" aria-hidden="true" focusable="false">
    <defs>
      <radialGradient id="sp-auth-aura"><stop stopColor="#7665ea" stopOpacity=".42" /><stop offset="1" stopColor="#6357d9" stopOpacity="0" /></radialGradient>
      <linearGradient id="sp-auth-orbit" x2="1" y2="1" gradientUnits="objectBoundingBox"><stop stopColor="#9088ef" stopOpacity=".73" /><stop offset=".55" stopColor="#5e6496" stopOpacity=".26" /><stop offset="1" stopColor="#6863b8" stopOpacity=".09" /></linearGradient>
      <linearGradient id="sp-auth-shell" x2=".82" y2="1"><stop stopColor="#c1bafb" /><stop offset=".22" stopColor="#9184e1" /><stop offset=".61" stopColor="#4e458c" /><stop offset="1" stopColor="#272741" /></linearGradient>
      <linearGradient id="sp-auth-side" x2=".35" y2="1"><stop stopColor="#7567bf" /><stop offset=".6" stopColor="#382f64" /><stop offset="1" stopColor="#1b1c33" /></linearGradient>
      <linearGradient id="sp-auth-face" x2=".3" y2="1"><stop stopColor="#282943" /><stop offset=".7" stopColor="#18192c" /><stop offset="1" stopColor="#131522" /></linearGradient>
      <linearGradient id="sp-auth-glass" x2="1" y2=".85"><stop stopColor="#9d99e0" stopOpacity=".22" /><stop offset=".7" stopColor="#7875bf" stopOpacity="0" /></linearGradient>
      <linearGradient id="sp-auth-eye" x2=".25" y2="1"><stop stopColor="#e1ddff" /><stop offset="1" stopColor="#9e91ff" /></linearGradient>
      <radialGradient id="sp-auth-floor"><stop stopColor="#0c0d19" stopOpacity=".92" /><stop offset="1" stopColor="#0c0d19" stopOpacity="0" /></radialGradient>
    </defs>
    <ellipse cx="325" cy="183" rx="250" ry="178" fill="url(#sp-auth-aura)" />
    <ellipse cx="324" cy="327" rx="176" ry="28" fill="url(#sp-auth-floor)" />
    <g className="sp-auth-orbits" fill="none" stroke="url(#sp-auth-orbit)">
      <ellipse cx="325" cy="200" rx="242" ry="98" transform="rotate(-15 325 200)" />
      <ellipse cx="325" cy="200" rx="212" ry="121" transform="rotate(15 325 200)" strokeDasharray="3 7" />
      <path d="M102 254C174 284 363 297 552 162" opacity=".42" />
      <circle cx="200" cy="112" r="3" fill="#9b92fa" />
      <circle cx="525" cy="197" r="3" fill="#9b92fa" />
      <circle cx="315" cy="317" r="2.8" fill="#9491d0" />
    </g>
    <g className="sp-auth-signals">
      {signals.map(({ label, Icon, x, y, trace }, index) => <g key={label}>
        <path d={trace} stroke="#7978b7" strokeOpacity=".67" fill="none" />
        <path className="sp-auth-pulse" style={{ animationDelay: `${index * 1.63}s` }} d={trace} stroke="#c1b6ff" strokeWidth="2" fill="none" pathLength="100" />
        <g transform={`translate(${x} ${y})`}>
          <rect width="120" height="40" rx="8" fill="#22243c" stroke="#494b77" />
          <rect x="9" y="8" width="24" height="24" rx="5" fill="#35335b" />
          <Icon x="14" y="13" size={14} color="#b7aaff" strokeWidth={1.65} />
          <text x="42" y="25" fill="#e0def2" fontSize="13" fontWeight="600">{label}</text>
          <circle cx="109" cy="11" r="2" fill={index === 3 ? "#d6b286" : "#9686ed"} />
        </g>
      </g>)}
    </g>
    <g className="sp-auth-pilot">
      <path d="M252 104l36-20a29 29 0 0 1 14-4h67a37 37 0 0 1 25 10l49 45a36 36 0 0 1 11 27v62a39 39 0 0 1-13 29l-47 44a38 38 0 0 1-26 10h-72a39 39 0 0 1-25-9l-50-42a38 38 0 0 1-14-30v-66a35 35 0 0 1 11-25z" fill="url(#sp-auth-side)" stroke="#7772a1" />
      <path d="M248 104l40-35a34 34 0 0 1 23-9h57a33 33 0 0 1 23 9l47 42a34 34 0 0 1 11 25v68a33 33 0 0 1-11 25l-47 42a33 33 0 0 1-23 9h-78a32 32 0 0 1-21-8l-50-43a35 35 0 0 1-12-26v-65a34 34 0 0 1 12-26z" fill="url(#sp-auth-shell)" stroke="#b4a9fa" strokeOpacity=".8" />
      <path d="M253 116l40-35a26 26 0 0 1 17-6h58a24 24 0 0 1 17 6l46 42a24 24 0 0 1 8 17v62a25 25 0 0 1-8 18l-45 41a26 26 0 0 1-18 7h-78a25 25 0 0 1-17-6l-47-41a24 24 0 0 1-8-18v-62a26 26 0 0 1 8-18z" fill="url(#sp-auth-face)" stroke="#877dc6" strokeOpacity=".73" />
      <path d="M224 137l76-57h65l-138 87z" fill="url(#sp-auth-glass)" />
      <path d="M227 195v12q0 7 6 12l22 19m116 22h-27m55-13 25-22" fill="none" stroke="#69648d" strokeOpacity=".74" />
      <Workflow x="313" y="99" size={29} color="#bcb2e9" strokeWidth={1.6} />
      <rect x="255" y="148" width="147" height="69" rx="24" fill="#141624" stroke="#535279" />
      <path d="M270 151h116" stroke="#bbb3ef" opacity=".21" />
      <g className="sp-auth-eye-open">
        <rect x="279" y="164" width="27" height="36" rx="13.5" fill="#252841" />
        <rect x="351" y="164" width="27" height="36" rx="13.5" fill="#252841" />
        <g className="sp-auth-gaze" fill="url(#sp-auth-eye)">
          <rect x="285" y="169" width="15" height="26" rx="7.5" />
          <rect x="357" y="169" width="15" height="26" rx="7.5" />
          <circle cx="290" cy="175" r="2" fill="#fbfaff" />
          <circle cx="362" cy="175" r="2" fill="#fbfaff" />
        </g>
      </g>
      <g className="sp-auth-eye-closed" stroke="#bbb0fc" strokeWidth="3" strokeLinecap="round" fill="none">
        <path d="M282 183q10 12 20 0m52 0q10 12 20 0" />
      </g>
      <path className="sp-auth-eye-success" d="m315 182 10 10 20-21" stroke="#b3f2dc" strokeWidth="4" fill="none" strokeLinecap="round" strokeLinejoin="round" />
      <path className="sp-auth-indicator" d="M319 235h20" fill="none" strokeWidth="3" strokeLinecap="round" />
    </g>
  </svg>;
}
