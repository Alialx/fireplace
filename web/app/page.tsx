import { FireplaceDoodle } from "@/components/fireplace-doodle";
import { Snow } from "@/components/snow";
import "./home.css";

const DESCRIPTION = "An autonomous multi-agent system that keeps your API integrations working.";

export default function Home() {
  return (
    <div className="home">
      <Snow />
      <h1>
        <svg viewBox="0 30 1000 160">
          <path id="title-curve" d="M100,182 Q500,100 900,182" fill="none" />
          <text className="title">
            <textPath href="#title-curve" startOffset="50%">
              Fireplace
            </textPath>
          </text>
        </svg>
      </h1>
      <p className="description">
        <svg viewBox="0 8 1000 72">
          <path id="description-curve" d="M10,72 Q500,-4 990,72" fill="none" />
          <text>
            <textPath href="#description-curve" startOffset="50%">
              {DESCRIPTION}
            </textPath>
          </text>
        </svg>
        <span>{DESCRIPTION}</span>
      </p>
      <FireplaceDoodle>
        <p className="hint">
          <svg viewBox="0 0 1000 132">
            <path id="hint-curve" d="M60,30 Q500,96 940,30" fill="none" />
            <path id="next-curve" d="M60,78 Q500,144 940,78" fill="none" />
            <text>
              <textPath href="#hint-curve" startOffset="50%">
                Open the presents to select a repository!
              </textPath>
            </text>
            <text className="next">
              <textPath href="#next-curve" startOffset="50%">
                Check the stockings for what&apos;s next!
              </textPath>
            </text>
          </svg>
        </p>
      </FireplaceDoodle>
    </div>
  );
}
