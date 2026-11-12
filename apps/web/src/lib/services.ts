/** The services on /services, in the home page's order. Original wording; product names belong to their owners. */
export type Service = {
  slug: string;
  title: string;
  tagline: string;
  summary: string;
  includes: string[];
  tools: string[];
};

export const SERVICES: Service[] = [
  {
    slug: "ai-automation",
    title: "AI Automation",
    tagline: "Hand the repetitive work to AI agents.",
    summary:
      "We find the multi-step, repetitive work that slows your team down, such as reading documents and emails, moving data between systems, and drafting replies and reports, and build AI agents that do it reliably. Every automation keeps a clear record of what it did, and hands anything unusual to the right person.",
    includes: [
      "Mapping your processes and picking the automations worth building first",
      "AI agents connected to the tools you already use",
      "Document and email understanding: extract, classify, summarise",
      "Human review steps for exceptions and approvals",
      "Monitoring, logs and ongoing improvement",
    ],
    tools: ["LLMs", "AI agents", "n8n / Make", "Python", "APIs"],
  },
  {
    slug: "ai-training",
    title: "AI Training",
    tagline: "Help your people use AI well, and safely.",
    summary:
      "Hands-on workshops and programmes that get teams using AI confidently in their everyday work. We tailor each session to the roles in the room, from practical prompting and everyday AI tools to building simple assistants, and cover the privacy and governance rules that keep your organisation protected.",
    includes: [
      "Role-based workshops for leaders, teams and specialists",
      "Practical prompting and everyday AI tools",
      "Building simple assistants and automations",
      "Data privacy, security and AI usage policies",
      "Follow-up sessions and internal champions",
    ],
    tools: ["ChatGPT", "Claude", "Gemini", "Microsoft Copilot", "Custom assistants"],
  },
  {
    slug: "databricks",
    title: "Databricks",
    tagline: "One platform for your data, analytics and AI.",
    summary:
      "We design, build and tidy up Databricks lakehouses, so your data engineering, analytics and machine learning work from one well-governed place. From the first pipelines to production models, we set it up to be reliable, cost-aware and easy for your team to run.",
    includes: [
      "Lakehouse architecture and Unity Catalog governance",
      "Data pipelines with Delta Lake and Spark",
      "Migration from older warehouses and Hadoop",
      "Machine learning with MLflow, from experiment to production",
      "Performance and cost optimisation",
    ],
    tools: ["Databricks", "Apache Spark", "Delta Lake", "MLflow", "Unity Catalog"],
  },
  {
    slug: "sap",
    title: "SAP",
    tagline: "Get more from the system that runs your business.",
    summary:
      "We help companies extend, integrate and modernise their SAP landscape: connecting SAP to the rest of their software, building the reports and apps people actually need, and planning the path to SAP S/4HANA, so finance, operations and sales work from the same, trusted data.",
    includes: [
      "Integrations between SAP and your other systems",
      "Custom reports, dashboards and Fiori apps",
      "Data migration and clean-up",
      "S/4HANA readiness and migration planning",
      "Support and enhancements",
    ],
    tools: ["SAP S/4HANA", "SAP BTP", "SAP Fiori", "ABAP", "OData APIs"],
  },
  {
    slug: "ai-ml",
    title: "AI & ML",
    tagline: "Models that turn your data into decisions.",
    summary:
      "From forecasting demand to classifying documents and recommending next steps, we build machine learning and generative AI solutions around your own data. We start with the decision you want to improve, prove the value quickly, then take the model into production with monitoring.",
    includes: [
      "Use-case discovery and feasibility checks",
      "Forecasting, classification and recommendation models",
      "Generative AI and search over your documents (RAG)",
      "Model deployment, APIs and monitoring",
      "Responsible AI: evaluation, bias and accuracy checks",
    ],
    tools: ["Python", "PyTorch", "scikit-learn", "LLMs", "Vector databases"],
  },
  {
    slug: "cyber-security",
    title: "Cyber Security",
    tagline: "Find the weak spots before someone else does.",
    summary:
      "We review your applications, cloud and processes for security risks, fix what matters most first, and build security into how you develop and run software. Clear, prioritised findings in plain language, with practical fixes rather than a long list of warnings.",
    includes: [
      "Security assessments of applications and cloud setups",
      "Secure code review and dependency checks",
      "Identity, access and secrets management",
      "Security built into CI/CD pipelines",
      "Policies and readiness for audits",
    ],
    tools: ["OWASP", "Cloud security tools", "SAST / DAST", "IAM", "SIEM"],
  },
  {
    slug: "cloud-services",
    title: "Cloud Services",
    tagline: "Infrastructure that is secure, observable and easy to change.",
    summary:
      "We plan and carry out moves to the cloud, set up infrastructure as code, and automate testing and deployment, so releases are routine rather than risky. We also look after cost: right-sized resources and clear visibility of what you spend.",
    includes: [
      "Cloud architecture and migration",
      "Infrastructure as code",
      "CI/CD pipelines and automated testing",
      "Monitoring, alerts and backups",
      "Cost reviews and optimisation",
    ],
    tools: ["AWS", "Azure", "Google Cloud", "Docker", "Terraform"],
  },
  {
    slug: "microsoft-technologies",
    title: "Microsoft Technologies",
    tagline: "Make the most of the Microsoft tools you already pay for.",
    summary:
      "We build on the Microsoft platform: business apps and workflows with the Power Platform, applications in .NET on Azure, and reports in Power BI, all connected to Microsoft 365 so your people can work where they already are.",
    includes: [
      ".NET applications and APIs on Azure",
      "Power Apps and Power Automate workflows",
      "Power BI reports and dashboards",
      "Microsoft 365 and SharePoint solutions",
      "Copilot and Azure OpenAI integrations",
    ],
    tools: [".NET", "Azure", "Power Platform", "Power BI", "Microsoft 365"],
  },
  {
    slug: "servicenow",
    title: "ServiceNow",
    tagline: "Workflows that move requests from ticket to done.",
    summary:
      "We configure and extend ServiceNow so IT, HR and customer requests flow smoothly from start to finish: tidy catalogues, automated approvals, integrations with your other systems, and dashboards that show where work gets stuck.",
    includes: [
      "IT service management setup and improvement",
      "Service catalogue items and automated workflows",
      "Integrations with your other systems",
      "Custom applications on the Now Platform",
      "Reporting and performance dashboards",
    ],
    tools: ["ServiceNow ITSM", "Flow Designer", "Integration Hub", "JavaScript", "REST APIs"],
  },
  {
    slug: "model-n",
    title: "Model N",
    tagline: "Revenue management for life sciences and high tech.",
    summary:
      "We support companies running Model N for pricing, contracts, rebates and compliance: integrating it with ERP and data platforms, building reports finance can rely on, and helping with upgrades so revenue processes stay accurate.",
    includes: [
      "Integrations with SAP and other ERP systems",
      "Data flows for pricing, contracts and rebates",
      "Reporting and analytics on revenue data",
      "Upgrade and migration support",
      "Testing and ongoing support",
    ],
    tools: ["Model N", "SAP", "SQL", "Integration platforms", "Data pipelines"],
  },
];
