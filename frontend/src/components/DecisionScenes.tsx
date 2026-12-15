type Props = {
  index: number;
};

const scenes = [
  { title: "A New Opportunity", subtitle: "Two paths. One important decision.", tag: "CAREER" },
  { title: "The Value of Money", subtitle: "Think about what you gain and what you risk.", tag: "FINANCE" },
  { title: "A Journey Ahead", subtitle: "Every destination begins with a choice.", tag: "EXPLORATION" },
  { title: "Risk or Reward?", subtitle: "What matters more: certainty or possibility?", tag: "DECISIONS" },
  { title: "The Power of Ideas", subtitle: "Different perspectives create new possibilities.", tag: "INNOVATION" },
  { title: "Time Is Valuable", subtitle: "Choose what deserves your time.", tag: "PRIORITIES" },
  { title: "The Better Choice", subtitle: "Look beyond the immediate reward.", tag: "JUDGMENT" },
  { title: "A Learning Journey", subtitle: "Growth begins when curiosity takes the lead.", tag: "LEARNING" },
  { title: "Finding a Solution", subtitle: "Temporary fixes or lasting answers?", tag: "PROBLEM SOLVING" },
  { title: "Today or Tomorrow?", subtitle: "Balance what you want with what you need.", tag: "PLANNING" },
  { title: "Human Connections", subtitle: "Every relationship brings a different perspective.", tag: "RELATIONSHIPS" },
  { title: "Family Matters", subtitle: "Some decisions are bigger than ourselves.", tag: "FAMILY" },
  { title: "Together We Grow", subtitle: "Different minds can build something meaningful.", tag: "TEAMWORK" },
  { title: "A New Challenge", subtitle: "Your next step might change your direction.", tag: "GROWTH" },
  { title: "Where You Belong", subtitle: "Your environment shapes your everyday life.", tag: "LIFESTYLE" },
  { title: "A Digital Choice", subtitle: "Discover what works best for you.", tag: "TECHNOLOGY" },
  { title: "A Taste of Choice", subtitle: "Small decisions reveal what we value.", tag: "DAILY LIFE" },
  { title: "The Clock Is Ticking", subtitle: "How do you decide when time is limited?", tag: "TIME" },
  { title: "Invest in Yourself", subtitle: "Every new skill creates another possibility.", tag: "EDUCATION" },
  { title: "Worth the Wait", subtitle: "Sometimes the best choice takes patience.", tag: "PATIENCE" },
  { title: "Listen Within", subtitle: "Your intuition is one voice in the process.", tag: "INTUITION" },
  { title: "Numbers and Meaning", subtitle: "Evidence can illuminate the path ahead.", tag: "ANALYSIS" },
  { title: "Compare the Possibilities", subtitle: "Look at the whole picture before deciding.", tag: "COMPARISON" },
  { title: "Your Own Direction", subtitle: "The right path is not always the popular one.", tag: "INDEPENDENCE" },
  { title: "Shape Your Future", subtitle: "Your decisions become part of your story.", tag: "FUTURE" },
];

function Art({ index }: Props) {
  const n = index % 25;

  switch (n) {
    case 0:
      return <>
        <rect x="65" y="100" width="145" height="205" rx="18" fill="#FFFFFF" />
        <rect x="85" y="125" width="105" height="15" rx="7" fill="#A69ACD" />
        <rect x="85" y="160" width="75" height="9" rx="4" fill="#DED9EB" />
        <rect x="85" y="180" width="95" height="9" rx="4" fill="#DED9EB" />
        <rect x="85" y="220" width="105" height="48" rx="12" fill="#E8E2F3" />
        <rect x="290" y="100" width="145" height="205" rx="18" fill="#8278B9" />
        <rect x="310" y="125" width="105" height="15" rx="7" fill="#E6DFF6" />
        <rect x="310" y="160" width="75" height="9" rx="4" fill="#FFFFFF" opacity=".5" />
        <rect x="310" y="180" width="95" height="9" rx="4" fill="#FFFFFF" opacity=".5" />
        <path d="M250 180 L270 200 L250 220 L230 200Z" fill="#D6A66F" />
      </>;
    case 1:
      return <>
        <ellipse cx="250" cy="300" rx="150" ry="24" fill="#8278B9" opacity=".2" />
        <rect x="105" y="135" width="100" height="155" rx="18" fill="#FFFFFF" />
        <path d="M125 135V110H185V135" stroke="#A69ACD" strokeWidth="9" fill="none" />
        <circle cx="155" cy="210" r="34" fill="#E8E2F3" />
        <text x="155" y="224" fontSize="42" textAnchor="middle" fill="#8278B9">$</text>
        <rect x="295" y="155" width="100" height="135" rx="18" fill="#D6A66F" />
        <path d="M315 155V130H375V155" stroke="#B98153" strokeWidth="9" fill="none" />
        <path d="M345 185L365 215L345 245L325 215Z" fill="#FFF4DF" />
      </>;
    case 2:
      return <>
        <path d="M70 280 Q240 50 430 280" fill="none" stroke="#FFFFFF" strokeWidth="8" strokeDasharray="12 12" />
        <path d="M115 265 L155 170 L195 265Z" fill="#A69ACD" />
        <path d="M295 265 L335 170 L375 265Z" fill="#D6A66F" />
        <path d="M155 170L155 115L195 170" fill="#8278B9" />
        <path d="M335 170L335 115L375 170" fill="#E5B78B" />
        <circle cx="250" cy="160" r="45" fill="#FFFFFF" />
        <path d="M230 160H270M250 140V180" stroke="#8278B9" strokeWidth="7" strokeLinecap="round" />
      </>;
    case 3:
      return <>
        <path d="M80 275L150 125L220 275Z" fill="#A69ACD" />
        <path d="M280 275L350 125L420 275Z" fill="#D6A66F" />
        <circle cx="150" cy="190" r="25" fill="#FFFFFF" />
        <circle cx="350" cy="190" r="25" fill="#FFF4DF" />
        <path d="M250 110L275 155H225Z" fill="#8278B9" />
        <path d="M250 155V260" stroke="#8278B9" strokeWidth="5" strokeDasharray="8 8" />
      </>;
    case 4:
      return <>
        <circle cx="250" cy="190" r="100" fill="#FFFFFF" />
        <circle cx="250" cy="190" r="70" fill="#E8E2F3" />
        <path d="M250 100L270 160L335 175L280 215L295 280L250 240L205 280L220 215L165 175L230 160Z" fill="#8278B9" />
        <circle cx="250" cy="190" r="20" fill="#F4D4B7" />
      </>;
    case 5:
      return <>
        <circle cx="250" cy="185" r="105" fill="#FFFFFF" />
        <circle cx="250" cy="185" r="75" fill="#E8E2F3" />
        <path d="M250 185L250 120M250 185L310 220M250 185L190 230" stroke="#8278B9" strokeWidth="8" strokeLinecap="round" />
        <circle cx="250" cy="185" r="13" fill="#D6A66F" />
        <circle cx="250" cy="95" r="15" fill="#D6A66F" />
      </>;
    case 6:
      return <>
        <rect x="75" y="110" width="145" height="180" rx="22" fill="#FFFFFF" />
        <rect x="280" y="110" width="145" height="180" rx="22" fill="#8278B9" />
        <path d="M115 165H180M115 190H180M115 215H180" stroke="#C7BFDF" strokeWidth="10" strokeLinecap="round" />
        <path d="M320 165H385M320 190H385M320 215H385" stroke="#FFFFFF" strokeWidth="10" strokeLinecap="round" opacity=".7" />
        <circle cx="147" cy="250" r="18" fill="#D6A66F" />
        <circle cx="352" cy="250" r="18" fill="#F4D4B7" />
      </>;
    case 7:
      return <>
        <path d="M160 280V130L250 80L340 130V280Z" fill="#FFFFFF" />
        <path d="M185 280V150L250 110L315 150V280" fill="#E8E2F3" />
        <path d="M220 185H280V280H220Z" fill="#A69ACD" />
        <path d="M185 165H215M285 165H315" stroke="#D6A66F" strokeWidth="12" />
        <path d="M250 80V45M232 55L250 35L268 55" stroke="#8278B9" strokeWidth="6" fill="none" />
      </>;
    case 8:
      return <>
        <rect x="90" y="130" width="125" height="150" rx="18" fill="#FFFFFF" />
        <rect x="285" y="130" width="125" height="150" rx="18" fill="#E8E2F3" />
        <path d="M125 170L180 170M125 195L180 195M125 220L165 220" stroke="#A69ACD" strokeWidth="8" strokeLinecap="round" />
        <path d="M320 170L375 170M320 195L375 195M320 220L360 220" stroke="#8278B9" strokeWidth="8" strokeLinecap="round" />
        <path d="M215 200H285M265 180L285 200L265 220" stroke="#D6A66F" strokeWidth="8" fill="none" strokeLinecap="round" />
      </>;
    case 9:
      return <>
        <circle cx="250" cy="190" r="105" fill="#FFFFFF" />
        <path d="M250 100V190L320 235" stroke="#8278B9" strokeWidth="10" fill="none" strokeLinecap="round" />
        <circle cx="250" cy="190" r="12" fill="#D6A66F" />
        <path d="M130 280H370" stroke="#A69ACD" strokeWidth="10" strokeLinecap="round" />
        <circle cx="145" cy="280" r="17" fill="#8278B9" />
        <circle cx="355" cy="280" r="17" fill="#D6A66F" />
      </>;
    case 10:
      return <>
        <circle cx="180" cy="160" r="55" fill="#FFFFFF" />
        <circle cx="320" cy="160" r="55" fill="#E8E2F3" />
        <path d="M115 285Q180 190 245 285" fill="#A69ACD" />
        <path d="M255 285Q320 190 385 285" fill="#8278B9" />
        <path d="M220 180L250 210L280 180" stroke="#D6A66F" strokeWidth="8" fill="none" />
      </>;
    case 11:
      return <>
        <circle cx="250" cy="110" r="35" fill="#D6A66F" />
        <circle cx="165" cy="160" r="28" fill="#A69ACD" />
        <circle cx="335" cy="160" r="28" fill="#8278B9" />
        <path d="M190 290Q190 175 250 175Q310 175 310 290Z" fill="#FFFFFF" />
        <path d="M90 290Q90 205 165 205Q220 205 220 290Z" fill="#D9D2EB" />
        <path d="M280 290Q280 205 335 205Q410 205 410 290Z" fill="#B8AED8" />
      </>;
    case 12:
      return <>
        <circle cx="250" cy="170" r="45" fill="#FFFFFF" />
        <circle cx="140" cy="210" r="32" fill="#A69ACD" />
        <circle cx="360" cy="210" r="32" fill="#D6A66F" />
        <path d="M250 220L140 270M250 220L360 270" stroke="#8278B9" strokeWidth="7" />
        <path d="M185 300Q185 240 250 240Q315 240 315 300Z" fill="#8278B9" />
      </>;
    case 13:
      return <>
        <path d="M250 70L330 130V250L250 310L170 250V130Z" fill="#FFFFFF" />
        <path d="M250 100L300 140V235L250 275L200 235V140Z" fill="#E8E2F3" />
        <path d="M250 130L275 180L250 230L225 180Z" fill="#8278B9" />
        <circle cx="250" cy="180" r="12" fill="#D6A66F" />
      </>;
    case 14:
      return <>
        <path d="M90 285V150L180 90L270 150V285Z" fill="#FFFFFF" />
        <path d="M270 285V150L360 90L450 150V285Z" fill="#DCD5ED" />
        <rect x="130" y="190" width="45" height="95" rx="8" fill="#A69ACD" />
        <rect x="310" y="190" width="45" height="95" rx="8" fill="#8278B9" />
        <path d="M180 90L270 150M360 90L450 150" stroke="#D6A66F" strokeWidth="6" />
      </>;
    case 15:
      return <>
        <rect x="110" y="110" width="280" height="175" rx="20" fill="#FFFFFF" />
        <rect x="130" y="130" width="240" height="135" rx="10" fill="#DCD5ED" />
        <circle cx="250" cy="195" r="48" fill="#8278B9" />
        <circle cx="250" cy="195" r="27" fill="#F4D4B7" />
        <path d="M75 300H425" stroke="#8278B9" strokeWidth="12" strokeLinecap="round" />
      </>;
    case 16:
      return <>
        <path d="M120 180H380L350 290H150Z" fill="#FFFFFF" />
        <circle cx="180" cy="150" r="42" fill="#D6A66F" />
        <circle cx="320" cy="150" r="42" fill="#A69ACD" />
        <path d="M160 145Q180 110 200 145M300 145Q320 110 340 145" stroke="#FFFFFF" strokeWidth="8" fill="none" />
        <path d="M210 220H290" stroke="#8278B9" strokeWidth="9" strokeLinecap="round" />
      </>;
    case 17:
      return <>
        <circle cx="250" cy="190" r="110" fill="#FFFFFF" />
        <circle cx="250" cy="190" r="82" fill="#E8E2F3" />
        <path d="M250 110V190L310 230" stroke="#8278B9" strokeWidth="10" strokeLinecap="round" fill="none" />
        <path d="M250 65V85M250 295V315M125 190H145M355 190H375" stroke="#D6A66F" strokeWidth="9" strokeLinecap="round" />
      </>;
    case 18:
      return <>
        <path d="M110 120Q250 65 390 120V280Q250 225 110 280Z" fill="#FFFFFF" />
        <path d="M250 105V265" stroke="#A69ACD" strokeWidth="5" />
        <path d="M140 150H220M140 180H220M140 210H210" stroke="#A69ACD" strokeWidth="9" strokeLinecap="round" />
        <path d="M280 150H360M280 180H360M280 210H350" stroke="#8278B9" strokeWidth="9" strokeLinecap="round" />
        <path d="M250 75L270 105H230Z" fill="#D6A66F" />
      </>;
    case 19:
      return <>
        <path d="M250 65L280 145L365 155L300 215L320 300L250 255L180 300L200 215L135 155L220 145Z" fill="#FFFFFF" />
        <circle cx="250" cy="185" r="40" fill="#D6A66F" />
        <path d="M250 125V95M310 185H340M190 185H160" stroke="#8278B9" strokeWidth="8" strokeLinecap="round" />
      </>;
    case 20:
      return <>
        <path d="M250 75C190 75 155 125 155 180C155 240 205 270 250 300C295 270 345 240 345 180C345 125 310 75 250 75Z" fill="#FFFFFF" />
        <path d="M250 120C220 120 200 145 200 175C200 210 225 230 250 250C275 230 300 210 300 175C300 145 280 120 250 120Z" fill="#E8E2F3" />
        <path d="M250 145V205M220 175H280" stroke="#8278B9" strokeWidth="8" strokeLinecap="round" />
      </>;
    case 21:
      return <>
        <rect x="90" y="110" width="150" height="175" rx="18" fill="#FFFFFF" />
        <rect x="260" y="110" width="150" height="175" rx="18" fill="#E8E2F3" />
        <path d="M120 235V195H145V235M160 235V165H185V235M200 235V140H220V235" fill="#A69ACD" />
        <path d="M290 235L320 195L345 215L380 155" stroke="#8278B9" strokeWidth="8" fill="none" strokeLinecap="round" />
        <circle cx="380" cy="155" r="10" fill="#D6A66F" />
      </>;
    case 22:
      return <>
        <rect x="80" y="120" width="120" height="165" rx="18" fill="#FFFFFF" />
        <rect x="280" y="120" width="120" height="165" rx="18" fill="#8278B9" />
        <path d="M105 160H175M105 190H175M105 220H175" stroke="#A69ACD" strokeWidth="9" strokeLinecap="round" />
        <path d="M305 160H375M305 190H375M305 220H375" stroke="#FFFFFF" strokeWidth="9" strokeLinecap="round" opacity=".7" />
        <path d="M200 200H280M260 180L280 200L260 220" stroke="#D6A66F" strokeWidth="8" fill="none" />
      </>;
    case 23:
      return <>
        <path d="M250 280L115 115M250 280L385 115" stroke="#FFFFFF" strokeWidth="12" strokeLinecap="round" />
        <path d="M115 115L75 170M115 115L165 115" stroke="#A69ACD" strokeWidth="8" fill="none" />
        <path d="M385 115L335 115M385 115L425 170" stroke="#D6A66F" strokeWidth="8" fill="none" />
        <circle cx="250" cy="280" r="25" fill="#8278B9" />
        <circle cx="115" cy="115" r="22" fill="#FFFFFF" />
        <circle cx="385" cy="115" r="22" fill="#FFFFFF" />
      </>;
    default:
      return <>
        <circle cx="250" cy="185" r="110" fill="#FFFFFF" />
        <path d="M250 85L280 155L355 185L280 215L250 285L220 215L145 185L220 155Z" fill="#8278B9" />
        <circle cx="250" cy="185" r="35" fill="#F4D4B7" />
        <path d="M250 50V75M250 295V320M115 185H140M360 185H385" stroke="#D6A66F" strokeWidth="8" strokeLinecap="round" />
      </>;
  }
}

export default function DecisionScenes({ index }: Props) {
  const scene = scenes[index % 25];

  return (
    <div
      key={index}
      className="relative flex min-h-[470px] flex-col justify-between overflow-hidden rounded-[30px] border border-white/70 bg-gradient-to-br from-[#F4F0FA] via-[#E8E2F3] to-[#EBDCCF] p-7 shadow-[0_20px_60px_rgba(65,54,95,.10)]"
    >
      <div className="absolute -right-20 -top-20 h-64 w-64 rounded-full bg-white/50 blur-3xl" />
      <div className="absolute -bottom-20 -left-20 h-64 w-64 rounded-full bg-[#D9C6E8]/60 blur-3xl" />

      <div className="relative z-10 flex items-center justify-between">
        <div>
          <p className="text-[10px] font-bold tracking-[.35em] text-[var(--dm-accent)]">
            DECISION MIRROR
          </p>
          <p className="mt-1 text-xs text-[var(--dm-ink-2)]">Your reflection journey</p>
        </div>
        <div className="rounded-full border border-white/80 bg-white/60 px-4 py-2 text-[10px] font-bold tracking-wider text-[var(--dm-accent)]">
          {scene.tag}
        </div>
      </div>

      <div className="relative z-10 mx-auto my-5 w-full max-w-[500px]">
        <svg
          viewBox="0 0 500 380"
          className="w-full overflow-visible drop-shadow-[0_15px_20px_rgba(80,65,120,.12)]"
          role="img"
          aria-label={scene.title}
        >
        
          <Art index={index} />
        </svg>
      </div>

      <div className="relative z-10">
        <p className="mb-2 text-[10px] font-bold tracking-[.3em] text-[var(--dm-accent)]">
          MOMENT {String(index + 1).padStart(2, "0")} / 25
        </p>
        <h2 className="text-3xl font-bold leading-tight tracking-tight text-[var(--dm-ink)]">
          {scene.title}
        </h2>
        <p className="mt-3 max-w-sm text-base leading-7 text-[var(--dm-ink-2)]">
          {scene.subtitle}
        </p>
      </div>
    </div>
  );
}