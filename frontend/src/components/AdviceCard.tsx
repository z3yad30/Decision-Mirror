type AdviceCardProps = {
  advice: {
    pattern: string;
    tension: string;
    options: string[];
    ranked_options: {
      option: string;
      rank: number;
      justification: string;
    }[];
  };
};

export default function AdviceCard({ advice }: AdviceCardProps) {
  return (
    <div
      style={{
        background: "#ffffff",
        border: "1px solid #e8e5ef",
        borderRadius: "20px",
        padding: "24px",
        marginTop: "24px",
        color: "#292735",
        boxShadow: "0 8px 24px rgba(41, 39, 53, 0.06)",
      }}
    >
      <h2 style={{ marginTop: 0, color: "#8175ad" }}>
        Your Decision Insights
      </h2>

      <section style={{ marginBottom: "20px" }}>
        <h3>🔍 Your Pattern</h3>
        <p>{advice.pattern}</p>
      </section>

      <section style={{ marginBottom: "20px" }}>
        <h3>⚖️ The Tension</h3>
        <p>{advice.tension}</p>
      </section>

      <section style={{ marginBottom: "20px" }}>
        <h3>💡 Available Options</h3>

        {advice.options.map((option, index) => (
          <div
            key={index}
            style={{
              background: "#f5f3fa",
              padding: "12px 16px",
              borderRadius: "12px",
              marginBottom: "8px",
            }}
          >
            {option}
          </div>
        ))}
      </section>

      <section>
        <h3>🏆 Ranked Recommendations</h3>

        {advice.ranked_options.map((item) => (
          <div
            key={item.rank}
            style={{
              border: "1px solid #e8e5ef",
              borderRadius: "14px",
              padding: "16px",
              marginBottom: "12px",
            }}
          >
            <strong style={{ color: "#8175ad" }}>
              Rank #{item.rank}
            </strong>

            <h4>{item.option}</h4>

            <p style={{ color: "#777582", marginBottom: 0 }}>
              {item.justification}
            </p>
          </div>
        ))}
      </section>
    </div>
  );
}