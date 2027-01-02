// The companies that receive what the player says, as this server is set up
const COMPANY = { gemini: "Google", groq: "Groq", openrouter: "OpenRouter", claude: "Anthropic", openai: "OpenAI" };

export const textServices = ({ providers = [] }) => providers.map((p) => COMPANY[p.name] || p.label);
export const services = (health) => [...new Set([health.live ? "OpenAI" : "Groq", ...textServices(health)])];
