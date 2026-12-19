# AI usage — Beat360

## Tools and purpose

I used ChatGPT and GitHub Copilot in Visual Studio Code to develop Beat360. AI was used extensively during development, as permitted by the build task. The application itself uses deterministic business rules rather than an AI model.

| Tool | How it was used |
| --- | --- |
| ChatGPT | Interpreting the business problem, proposing a BDM-first MVP, simplifying the stack, preparing implementation prompts, guiding manual tests, reviewing the submitted source and drafting documentation and deployment instructions. |
| GitHub Copilot | Inspecting CSV schemas, writing profiling and import scripts, implementing SQLite and FastAPI, generating templates and workflow logic, adding the management dashboard, Docker configuration and automated tests, and correcting implementation errors. |

## Development process

I worked in phases rather than requesting an entire application at once: data exploration; database and backend; BDM workflow; management and deployment. I chose a single FastAPI/Jinja2 application instead of a separate React frontend to reduce complexity and finish within the available time and AI credits. I did not use an external clarification round; uncertain business rules were documented as assumptions.

## A specific AI error and how it was caught

During the first data profiling phase, Copilot reported that the four CSVs contained 4,784 data rows. This was inconsistent with the individual file counts: 820 outlets, 2,142 billing rows, 5,904 visits and 12 BDMs. The correct sum is 8,878. The subsequent profiling run cross-checked the individual counts and corrected the total. ChatGPT also identified the discrepancy by adding the reported counts. I reviewed the corrected output before proceeding with the database import. This demonstrated why AI-generated summaries must be checked against source records rather than accepted at face value.

A separate issue surfaced during profiling: abbreviated-month onboarding dates such as `01-Apr-21` needed additional parsing support. Copilot corrected the parser after inspecting the source values.

## Validation and human review

I ran the application locally and manually exercised the BDM workflow, including the Madurai outlet Big C Electronics (OA0460), location status, checklist submission and follow-up creation. I inspected the mobile layout and confirmed the follow-up was displayed. The remote location test was treated as outside the proximity threshold rather than as a verified visit. I also checked the management application and reported that the project was working well.

Copilot reported 14 passing tests after the backend phase, 19 after the BDM workflow and 22 after the management phase. ChatGPT independently reran the final 22 tests and checked fresh-database startup. Docker execution was not verified because Docker was unavailable in the development environment. AI-assisted documentation was checked against the uploaded implementation; live deployment is a separate verification step.

## Responsibility and limitations

AI suggestions were not treated as confirmed business requirements. Missing balances and coordinates were not invented; historical logs were not treated as proof of visits; and QR/GPS signals were not represented as conclusive verification. The checklist and prioritization rules are MVP assumptions. I remain responsible for understanding the submitted implementation, its limitations and the demonstration.
