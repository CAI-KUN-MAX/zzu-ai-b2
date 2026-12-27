/** Original paper and folder illustration. The document lifts on hover or drop. */
export function ResumeArt() {
  return (
    <svg className="resume-art" width="100%" viewBox="0 0 320 240" fill="none" aria-hidden>
      <defs>
        <linearGradient id="folder-back" x2=".7" y2="1">
          <stop stopColor="#52baff"/><stop offset=".36" stopColor="#007af2"/><stop offset="1" stopColor="#0046bc"/>
        </linearGradient>
        <linearGradient id="folder-front" x1=".42" x2=".54" y2="1">
          <stop stopColor="#8ddcff"/><stop offset=".23" stopColor="#55bfff"/>
          <stop offset=".78" stopColor="#2390fc"/><stop offset="1" stopColor="#1175ed"/>
        </linearGradient>
        <linearGradient id="folder-shine" x1=".2" y1="0" x2=".38" y2="1">
          <stop stopColor="white" stopOpacity=".74"/><stop offset=".45" stopColor="white" stopOpacity=".08"/>
          <stop offset="1" stopColor="#0036a6" stopOpacity=".16"/>
        </linearGradient>
        <linearGradient id="paper" x1=".2" x2=".4" y2="1">
          <stop stopColor="white"/><stop offset=".53" stopColor="#f9fcff"/><stop offset=".84" stopColor="#bccfea"/>
        </linearGradient>
        <linearGradient id="pin" x1=".13" y1="0" x2=".71" y2="1">
          <stop stopColor="white"/><stop offset=".55" stopColor="#fcfeff"/><stop offset="1" stopColor="#d2eaff"/>
        </linearGradient>
        <linearGradient id="seal" x1="0" y1="0" x2=".9" y2="1">
          <stop stopColor="#35b6ff"/><stop offset="1" stopColor="#0362de"/>
        </linearGradient>
        <linearGradient id="spark" x1="0" y1="0" x2=".6" y2="1">
          <stop stopColor="#ffe1a1"/><stop offset=".5" stopColor="#ffc241"/><stop offset="1" stopColor="#f79402"/>
        </linearGradient>
        <filter id="floor" x="-100%" y="-500%" width="300%" height="1100%"><feGaussianBlur stdDeviation="9"/></filter>
        <filter id="depth" x="-50%" y="-50%" width="200%" height="200%">
          <feDropShadow dx="1" dy="5" stdDeviation="6" floodColor="#002964" floodOpacity=".22"/>
        </filter>
        <filter id="paper-depth" x="-30%" y="-25%" width="160%" height="150%">
          <feDropShadow dx="0" dy="1" stdDeviation="3" floodColor="#164486" floodOpacity=".2"/>
        </filter>
        <path id="glint" d="M0 -17C2 -6 5 -3 15 0C5 3 2 6 0 17C-2 6 -5 3 -15 0C-5 -3 -2 -6 0 -17Z" />
      </defs>
      <ellipse cx="159" cy="208" rx="99" ry="6" fill="#0059be" opacity=".26" filter="url(#floor)" />
      <g transform="rotate(-5 160 148)">
        <path d="M52 80Q52 64 68 64H113Q120 64 126 70L134 78Q138 82 146 82H243Q259 82 259 98V188Q259 205 242 205H70Q52 205 52 187Z" fill="url(#folder-back)" />
        <path d="M54 93V80Q54 66 68 66H113Q120 66 125 72" stroke="#fff" strokeOpacity=".4" strokeWidth="2"/>
        <g className="art-papers">
          <g transform="rotate(15 167 130)" filter="url(#paper-depth)">
            <rect x="98" y="39" width="139" height="132" rx="12" fill="#dfe9fa" stroke="#fff" strokeWidth="2" />
          </g>
          <g transform="rotate(-5 151 111)" filter="url(#paper-depth)">
            <rect x="86" y="29" width="139" height="137" rx="12" fill="url(#paper)" stroke="#fff" strokeWidth="2"/>
            <circle cx="118" cy="62" r="19" fill="#d6ecff"/>
            <circle cx="118" cy="57" r="6.8" fill="#58a7fd"/>
            <path d="M106 74a12 12 0 0 1 24 0 17 17 0 0 1-24 0" fill="#58a7fd"/>
            <rect x="147" y="51" width="49" height="7" rx="3.5" fill="#80bafd"/>
            <path d="M150 68H205M104 94H200M104 108H171" stroke="#cfdded" strokeWidth="5.5" strokeLinecap="round"/>
          </g>
        </g>
        <path d="M56 123Q54 110 68 110H248Q266 110 264 127L256 191Q254 205 239 205H75Q62 205 61 190Z" fill="#004fb4" />
        <path d="M46 122Q44 107 60 107H249Q265 107 263 124L256 188Q254 203 239 203H75Q60 203 58 189Z" fill="url(#folder-front)" stroke="url(#folder-shine)" strokeWidth="2"/>
        <path d="M48 124Q45 109 60 109H248Q260 109 261 118" stroke="white" strokeOpacity=".52" strokeWidth="2"/>
        <path d="M59 187Q61 202 75 202H240Q253 202 255 189" stroke="white" strokeOpacity=".2" strokeWidth="1.2"/>
        <g transform="translate(242 177) rotate(6)" filter="url(#depth)">
          <circle r="34" fill="url(#pin)" stroke="#fff" strokeWidth="2"/>
          <path d="M-14 0L-4 10L15 -10" stroke="url(#seal)" strokeWidth="8" strokeLinecap="round" strokeLinejoin="round"/>
        </g>
      </g>
      <g fill="url(#spark)">
        <use href="#glint" transform="translate(49 61) rotate(-11) scale(1.13)"/>
        <use href="#glint" transform="translate(25 85) scale(.53)"/>
      </g>
      <use href="#glint" transform="translate(270 46) rotate(8) scale(.73)" fill="url(#folder-front)" />
    </svg>
  );
}
