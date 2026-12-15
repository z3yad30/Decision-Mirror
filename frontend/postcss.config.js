import autoprefixer from "autoprefixer";
import tailwindcss from "tailwindcss";

import theme from "./postcss.theme.js";

export default {
  plugins: [tailwindcss(), theme(), autoprefixer()],
};
