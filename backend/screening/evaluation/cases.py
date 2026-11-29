"""A labeled set for measuring the matching: synthetic résumés, requirements, and the
verdict a recruiter would give each one.

Every name, company and address is made up. The set leans on what is hard:
aliases ("k8s", "JS"), synonyms across Spanish and English, requirements in one
language against résumés in the other, years counted from partial dates,
language levels, and false friends ("Java" is not JavaScript, "excelente" is
not Excel). Each case says what makes it hard, and the fragment of the line
that should be cited as evidence, if any.

Labels are a person's judgment, not the matcher's output: when the matcher
disagrees, the report lists the case, and the threshold decides if it's still good
enough. Add cases here when a recruiter's correction (`export_screening_cases`)
shows something the set misses.
"""

from dataclasses import dataclass, field

MEETS, PARTIAL, NO = "meets", "partial", "no_evidence"


@dataclass(frozen=True)
class Case:
    requirement: str
    expected: str
    # A fragment of the résumé line that proves it; None when nothing should.
    evidence: str | None = None
    kind: str = "must"
    why: str = ""


@dataclass(frozen=True)
class LabeledResume:
    name: str  # the candidate's (fictional) name, for redaction
    job_language: str
    lines: tuple[str, ...]
    cases: tuple[Case, ...] = field(default_factory=tuple)


RESUMES: tuple[LabeledResume, ...] = (
    LabeledResume(
        name="Mateo Rivera",
        job_language="en",
        lines=(
            "Mateo Rivera",
            "Backend Engineer · Monterrey, NL · mateo.rivera@example.com",
            "Summary",
            "Backend engineer with nine years building Python APIs for logistics and payments.",
            "Experience",
            "Senior Backend Engineer, Logística Norte (Jan 2019 – Present)",
            "• Led the move of 40 services to Python 3.12 and FastAPI; p95 latency down 35%.",
            "• Ran our EKS clusters in production for three years: Helm, autoscaling, on-call.",
            "• Tuned Postgres queries and indexes for a 2 TB orders database.",
            "Backend Developer, Grupo Andino (2016 – 2018)",
            "• Django REST APIs for 2M customers; Celery and RabbitMQ for billing jobs.",
            "• Mentored three junior developers through their first year.",
            "Education",
            "B.Sc. Computer Systems Engineering, Tecnológico de Monterrey, 2011 – 2015",
            "Skills",
            "Python, FastAPI, Django, k8s, Kafka, Terraform, AWS, JS",
            "Languages",
            "Spanish (native), English (C1)",
        ),
        cases=(
            Case("5+ years building APIs in Python", MEETS, "Jan 2019 – Present", why="years"),
            Case("Kubernetes in production", MEETS, "EKS clusters", why="alias: EKS"),
            Case("PostgreSQL performance tuning", MEETS, "Tuned Postgres", why="alias: Postgres"),
            Case("Message queues such as Kafka or RabbitMQ", MEETS, "RabbitMQ", "nice", "either"),
            Case("Mentoring junior engineers", MEETS, "Mentored three junior", "nice"),
            Case("JavaScript", MEETS, "JS", "nice", why="alias: JS"),
            Case("Java", NO, why="false friend: JavaScript"),
            Case("Advanced English", MEETS, "English (C1)", why="level"),
            Case("10+ years of experience", PARTIAL, "Jan 2019 – Present", why="years: 9.9"),
        ),
    ),
    LabeledResume(
        name="Valentina Cruz",
        job_language="en",
        lines=(
            "Valentina Cruz",
            "Ingeniera de software · Guadalajara, Jal. · valentina.cruz@example.com",
            "Perfil",
            "Ingeniera backend con seis años en fintech y retail.",
            "Experiencia laboral",
            "Backend Engineer, Fintech Pacífico — mar 2021 – actual",
            "• Servicios en Go y Python para el checkout: 3,000 órdenes por minuto.",
            "• Opero los clústeres de Kubernetes (GKE) del checkout desde 2022.",
            "Data Engineer, Retail Occidente — ene 2019 – feb 2021",
            "• Migraciones de PostgreSQL sin tiempo de inactividad; pipelines en Airflow.",
            "Formación académica",
            "Ingeniería en Computación, Universidad de Guadalajara, 2014 – 2018",
            "Habilidades técnicas",
            "Python, Go, Kubernetes, PostgreSQL, Airflow, Kafka",
            "Idiomas",
            "Español (nativo), inglés (B2)",
        ),
        cases=(
            Case("Python", MEETS, "Go y Python", why="English requirement, Spanish résumé"),
            Case("Kubernetes operations", MEETS, "Kubernetes (GKE)", why="cross-language"),
            Case(
                "Data pipelines with Airflow", MEETS, "pipelines en Airflow", why="cross-language"
            ),
            Case("Advanced English (C1)", PARTIAL, "inglés (B2)", "nice", "level: B2 < C1"),
            Case("React front-end development", NO, why="nothing like it"),
            Case("4+ years with Python", MEETS, "mar 2021 – actual", why="years, Spanish dates"),
            Case(
                "Zero-downtime database migrations",
                MEETS,
                "Migraciones de PostgreSQL",
                why="meaning across languages",
            ),
        ),
    ),
    LabeledResume(
        name="Rodrigo Salinas",
        job_language="es",
        lines=(
            "Rodrigo Salinas",
            "Contador público · Querétaro, Qro. · rodrigo.salinas@example.com · 442 555 0199",
            "Experiencia",
            "Contador sénior, Grupo Industrial del Bajío (2018 – 2024)",
            "• Cierres mensuales y conciliaciones bancarias de 12 cuentas.",
            "• Timbrado de CFDI 4.0 y declaraciones mensuales ante el SAT.",
            "Auxiliar contable, Despacho Ruiz (2015 – 2018)",
            "• Registro de pólizas y facturación electrónica.",
            "Educación",
            "Licenciatura en Contaduría Pública, Universidad Autónoma de Querétaro, 2010 – 2014",
            "Habilidades",
            "SAP Business One, Excel avanzado, CONTPAQi",
        ),
        cases=(
            Case("Licenciatura en Contaduría", MEETS, "Licenciatura en Contaduría"),
            Case("Cierres mensuales y conciliaciones bancarias", MEETS, "Cierres mensuales"),
            Case("CFDI 4.0 y obligaciones fiscales ante el SAT", MEETS, "CFDI 4.0"),
            Case("SAP Business One", MEETS, "SAP Business One", "nice"),
            Case("5+ años en contabilidad", MEETS, "2018 – 2024", why="years, by meaning"),
            Case("Inglés avanzado", NO, why="no languages at all"),
            Case("Power BI", NO, kind="nice", why="false friend: Excel"),
            Case("Manejo de Excel", MEETS, "Excel avanzado"),
        ),
    ),
    LabeledResume(
        name="Daniela Ríos",
        job_language="es",
        lines=(
            "Daniela Ríos",
            "Account Executive · Ciudad de México · daniela.rios@example.com",
            "Summary",
            "B2B account executive selling software to manufacturers.",
            "Experience",
            "Account Executive, Industrial Cloud (Mar 2022 – Present)",
            "• Consultative selling to plant managers; closed 1.2M USD in 2024.",
            "• Managed the pipeline in Salesforce and forecast every week.",
            "Sales Representative, Distribuidora Norte (2019 – 2021)",
            "• Sold industrial supplies to 40 accounts in Nuevo León.",
            "Languages",
            "Spanish (native), English (fluent)",
        ),
        cases=(
            Case(
                "2+ años en ventas consultivas B2B",
                MEETS,
                "Consultative selling",
                why="Spanish requirement, English résumé, years",
            ),
            Case("Manejo de un CRM", MEETS, "Salesforce", why="alias: Salesforce is a CRM"),
            Case("Cartera de clientes en el sector industrial", MEETS, "industrial", "nice"),
            Case("Inglés avanzado", MEETS, "English (fluent)", why="level: fluent"),
            Case("Licencia de manejo vigente", NO, why="nothing like it"),
            Case("Experiencia en marketing digital", NO, kind="nice", why="near miss: sales"),
        ),
    ),
    LabeledResume(
        name="Sofía Herrera",
        job_language="es",
        lines=(
            "Sofía Herrera",
            "Diseñadora de producto · Ciudad de México · sofia.herrera@example.com",
            "Perfil profesional",
            "Diseñadora de producto con cinco años en SaaS B2B.",
            "Experiencia",
            "Product Designer, SaaS de nómina — ene 2020 – actual",
            "• Investigación con usuarios: 40 entrevistas y pruebas de usabilidad.",
            "• Sistema de diseño en Figma que usan seis equipos.",
            "Educación",
            "Licenciatura en Diseño Industrial, UAM, 2014 – 2019",
            "Habilidades",
            "Figma, prototipado, nociones de HTML y CSS",
        ),
        cases=(
            Case("Figma a nivel avanzado", MEETS, "Figma"),
            Case("Investigación con usuarios", MEETS, "Investigación con usuarios"),
            Case("Experiencia construyendo un sistema de diseño", MEETS, "Sistema de diseño"),
            Case("Nociones de HTML y CSS", MEETS, "HTML y CSS", "nice"),
            Case("Experiencia con Java", NO, why="nothing like it"),
            Case("Animación 3D", NO, kind="nice", why="near miss: design"),
        ),
    ),
    LabeledResume(
        name="Camila Ortega",
        job_language="en",
        lines=(
            "Camila Ortega",
            "Full-stack developer · Mexico City · camila.ortega@example.com",
            "Experience",
            "Full-stack Developer, Digital Agency (2022 – 2025)",
            "• Websites and dashboards in React and Node.js for twelve clients.",
            "Junior developer, freelance (2020 – 2022)",
            "• WordPress and PHP sites with MySQL databases.",
            "Education",
            "B.Sc. Informatics, UNAM, 2016 – 2020",
            "Skills",
            "JavaScript, TypeScript, React, Node.js, MySQL",
            "Languages",
            "English (intermediate, B1)",
        ),
        cases=(
            Case("5+ years building APIs in Python", NO, why="no Python"),
            Case("Kubernetes in production", NO, why="nothing like it"),
            Case("SQL databases", MEETS, "MySQL", why="alias: MySQL is SQL"),
            Case("React", MEETS, "React"),
            Case("TypeScript", MEETS, "TypeScript", "nice"),
            Case("Advanced English", PARTIAL, "English (intermediate, B1)", why="level: B1"),
            Case("Java", NO, why="false friend: JavaScript"),
            Case("3+ years of web development", MEETS, "2022 – 2025", why="years, by meaning"),
        ),
    ),
    LabeledResume(
        name="Jorge Pineda",
        job_language="es",
        lines=(
            "Jorge Pineda",
            "Supervisor de almacén · Monterrey, N.L. · 81 5555 0123",
            "Experiencia",
            "Supervisor de almacén, Logística del Norte (ene 2020 – actual)",
            "• Coordino un equipo de 15 montacarguistas en dos turnos.",
            "• Inventarios cíclicos con SAP y reducción de mermas del 18%.",
            "Montacarguista, Bodegas Regias (2016 – 2019)",
            "• Operación de montacargas y carga de tráileres.",
            "Certificaciones",
            "Operador de montacargas certificado (DC-3), 2017",
            "Educación",
            "Bachillerato técnico, CONALEP, 2013 – 2016",
        ),
        cases=(
            Case("Liderazgo de equipos de trabajo", MEETS, "Coordino un equipo", why="meaning"),
            Case("Manejo de inventarios", MEETS, "Inventarios cíclicos"),
            Case("Operación de montacargas", MEETS, "montacargas"),
            Case("Licencia federal de conducir", NO, why="nothing like it"),
            Case("3+ años como supervisor", MEETS, "ene 2020 – actual", why="years"),
            Case("Inglés intermedio", NO, why="no languages at all"),
            Case("SAP", MEETS, "con SAP", "nice"),
        ),
    ),
    LabeledResume(
        name="Paula Méndez",
        job_language="es",
        lines=(
            "Paula Méndez",
            "Data Analyst · Guadalajara · paula.mendez@example.com",
            "Experience",
            "Data Analyst, Retail Pacífico (Feb 2021 – Present)",
            "• Built Power BI dashboards for 30 stores; weekly sales reports.",
            "• Wrote advanced SQL with window functions on BigQuery.",
            "• Forecasting models in Python with pandas.",
            "Education",
            "B.A. Economics, ITAM, 2015 – 2019",
            "Languages",
            "Spanish (native), English (C2)",
        ),
        cases=(
            Case("SQL avanzado", MEETS, "advanced SQL", why="Spanish requirement, English résumé"),
            Case("Python con pandas", MEETS, "pandas"),
            Case("Power BI o Looker", MEETS, "Power BI", why="either"),
            Case("Inglés avanzado", MEETS, "English (C2)", why="level: C2"),
            Case("Experiencia en contabilidad", NO, why="near miss: economics"),
            Case(
                "Modelos de pronóstico de demanda",
                MEETS,
                "Forecasting models",
                why="meaning across languages",
            ),
            Case("Tableau", NO, kind="nice", why="near miss: Power BI"),
        ),
    ),
)
