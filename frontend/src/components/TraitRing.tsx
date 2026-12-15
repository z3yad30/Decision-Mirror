type TraitRingProps = {
  value: number | null;
  color: string;
  size?: number;
  stroke?: number;
  delay?: number;
};

export function TraitRing({
  value,
  color,
  size = 84,
  stroke = 7,
  delay = 0,
}: TraitRingProps) {
  const radius = (size - stroke) / 2;
  const circumference = 2 * Math.PI * radius;
  const pct = Math.max(0, Math.min(1, value ?? 0));
  const offset = circumference * (1 - pct);

  return (
    <svg
      aria-hidden="true"
      className="dm-ring-glow shrink-0"
      height={size}
      viewBox={`0 0 ${size} ${size}`}
      width={size}
    >
      <circle
        cx={size / 2}
        cy={size / 2}
        fill="none"
        r={radius}
        stroke="var(--dm-line)"
        strokeWidth={stroke}
      />
      <circle
        className="dm-ring-arc"
        cx={size / 2}
        cy={size / 2}
        fill="none"
        r={radius}
        stroke={color}
        strokeDasharray={circumference}
        strokeLinecap="round"
        strokeWidth={stroke}
        style={
          {
            "--dash": circumference,
            "--offset": offset,
            "--delay": `${delay}s`,
          } as React.CSSProperties
        }
        transform={`rotate(-90 ${size / 2} ${size / 2})`}
      />
      <text
        className="dm-num"
        dominantBaseline="central"
        fill="var(--dm-ink)"
        fontSize={size * 0.29}
        textAnchor="middle"
        x="50%"
        y="52%"
      >
        {value === null ? "–" : Math.round(pct * 100)}
      </text>
    </svg>
  );
}
