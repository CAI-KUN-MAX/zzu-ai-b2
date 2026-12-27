import { useId } from "react";

export type OrbState = "ready" | "waiting" | "typing" | "listening" | "thinking" | "reply" | "feedback" | "complete";

// The light stays fixed while three refractive layers move inside the glass.
// The sphere is decorative. Status, question and progress are also real text.
export function InterviewerOrb({ state }: { state: OrbState }) {
  const id = useId().replace(/:/g, "");
  const paint = (name: string) => `url(#${id}-${name})`;
  return (
    <div className="iv-orb" data-state={state} aria-hidden="true">
      <svg viewBox="0 0 200 200" fill="none">
        <defs>
          <clipPath id={`${id}-clip`}><circle cx="100" cy="100" r="94" /></clipPath>
          <radialGradient id={`${id}-glass`} cx=".38" cy=".22" r=".8">
            <stop stopColor="var(--iv-ice)" />
            <stop offset=".38" stopColor="var(--iv-aqua)" />
            <stop offset=".75" stopColor="var(--iv-water)" />
            <stop offset=".94" stopColor="var(--iv-deep)" />
            <stop offset="1" stopColor="var(--iv-ice)" />
          </radialGradient>
          <linearGradient id={`${id}-sea`} x1=".16" x2=".85" y1=".25" y2=".74">
            <stop stopColor="var(--iv-mint)" />
            <stop offset=".42" stopColor="var(--iv-aqua)" stopOpacity=".32" />
            <stop offset=".81" stopColor="var(--iv-water)" />
            <stop offset="1" stopColor="var(--iv-deep)" />
          </linearGradient>
          <linearGradient id={`${id}-bend`} x1=".04" x2=".94" y1=".42" y2=".59">
            <stop stopColor="var(--iv-water)" />
            <stop offset=".4" stopColor="var(--iv-ice)" stopOpacity=".96" />
            <stop offset=".74" stopColor="var(--iv-pearl)" />
            <stop offset="1" stopColor="var(--iv-deep)" />
          </linearGradient>
          <radialGradient id={`${id}-foam`} cx=".7" cy=".33" r=".8">
            <stop stopColor="var(--iv-ice)" />
            <stop offset=".5" stopColor="var(--iv-aqua)" stopOpacity=".88" />
            <stop offset="1" stopColor="var(--iv-water)" stopOpacity="0" />
          </radialGradient>
          <radialGradient id={`${id}-rim`} cx=".5" cy=".5" r=".5">
            <stop offset=".58" stopColor="var(--iv-sheen)" stopOpacity="0" />
            <stop offset=".87" stopColor="var(--iv-sheen)" stopOpacity=".22" />
            <stop offset=".96" stopColor="var(--iv-sheen)" stopOpacity=".76" />
            <stop offset=".99" stopColor="var(--iv-sheen)" stopOpacity=".1" />
          </radialGradient>
          <linearGradient id={`${id}-glint`} x2=".12" y2=".84">
            <stop stopColor="var(--iv-sheen)" stopOpacity=".94" />
            <stop offset="1" stopColor="var(--iv-sheen)" stopOpacity="0" />
          </linearGradient>
        </defs>
        <g className="iv-orb-inner">
          <circle cx="100" cy="100" r="94" fill={paint("glass")} />
          <g clipPath={paint("clip")}>
            <g className="iv-orb-tide">
              <path d="M-10 44C55 2 61 168 141 77C173 38 193 61 210 119V210H-10Z" fill={paint("sea")} />
              <path d="M4 94C62 95 77 35 133 49C187 62 198 153 216 92C174 188 120 120 84 140C40 164 11 134 4 94Z" fill={paint("foam")} />
            </g>
            <g className="iv-orb-ribbon">
              <path d="M-8 88C51 197 133 17 200 41C176 43 175 111 128 141C52 193 14 134-8 88Z" fill={paint("bend")} />
              <path d="M14 112C66 168 139 38 190 42C137 42 62 177 14 112Z" fill="var(--iv-sheen)" />
              <path d="M37 153C125 229 186 49 177 68C166 148 89 226 37 153Z" fill={paint("glint")} />
            </g>
            <g className="iv-orb-swell">
              <path d="M10 47C33 118 101 18 160 105C121 82 80 156 43 132C23 119 16 87 10 47Z" fill={paint("foam")} />
              <path d="M17 105C45 170 144 50 199 92C153 70 140 139 90 150C41 163 27 134 17 105Z" fill={paint("sea")} opacity=".74" />
            </g>
          </g>
          <circle cx="100" cy="100" r="94" fill={paint("rim")} />
          <ellipse cx="80" cy="51" rx="61" ry="36" transform="rotate(-24 80 51)" fill={paint("glint")} opacity=".75" />
          <path d="M37 44C55 20 93 10 116 18C87 18 62 30 37 44Z" fill="var(--iv-sheen)" opacity=".9"/>
          <path d="M101 185C140 181 177 150 183 111C185 144 146 185 101 185Z" fill="var(--iv-sheen)" />
        </g>
      </svg>
    </div>
  );
}
