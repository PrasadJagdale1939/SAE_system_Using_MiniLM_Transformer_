# Automatic Subjective Answer Evaluation System (SAE)

SAE is a FastAPI application for timed short-answer exams. It uses a pretrained MiniLM model to compare English student answers with teacher-provided reference answers and suggest marks. Teachers review each submission before publishing results.

- **Teachers** create classrooms, write exams, set maximum marks, and review suggested scores alongside the submitted answers. They can adjust marks, add feedback, and publish the confirmed results.
- **Students** join classrooms with a code, take timed exams with autosave, and revisit their submitted answers, marks, and feedback after publication.

## Run the dashboard demo in VS Code

Extract this ZIP, open the `SAE-Classroom-FastAPI` folder in VS Code, and run these commands in a PowerShell terminal.

```powershell
cd .\sae_api
Remove-Item Env:SAE_DATABASE_URL -ErrorAction SilentlyContinue
uv run --python 3.12 --with uvicorn python -m uvicorn sae_demo.app:app --port 8010
```

Open http://127.0.0.1:8010. Sign in with one of the accounts in the bundled local demo database.

| Role | Email | Password |
| --- | --- | --- |
| Teacher (Maya Sen) | `maya@example.com` | `SAE-Demo-2026` |
| Student (Alex Lee) | `student@example.com` | `SAE-Demo-2026` |

Maya's dashboard contains Database Systems and Applied Data Science, with one draft exam and one open exam. The student is already enrolled in both classrooms. Vercel uses its own PostgreSQL database and accounts.

## Hosted demo sign-in

Use the shared accounts below to try both roles on the hosted demo. Use sample classroom data when testing.

| Role | Email | Password |
| --- | --- | --- |
| Teacher | `prasad2004@gmail.com` | `1111111111` |
| Student | `example@gmail.com` | `1111111111` |

## System architecture

```mermaid
flowchart TB
    Teacher["Teacher dashboard"]
    Student["Student dashboard"]

    subgraph Backend["FastAPI application"]
        Routes["Login, sessions and role checks"]
        Workflow["Classrooms, exams, submissions and review"]
        Model["MiniLM inference with ONNX Runtime"]
        Routes --> Workflow
        Workflow -->|Answer and reference| Model
        Model -->|Similarity and suggested mark| Workflow
    end

    Teacher <-->|Exam setup, review and publication| Routes
    Student <-->|Exam, answer drafts and results| Routes
    Workflow <-->|SQLAlchemy| DB[("SQLite locally / PostgreSQL for hosting")]
    Routes <-->|Accounts and sessions| DB
```

FastAPI renders the dashboards with Jinja2 templates. The browser sends draft answers as JSON and can display a countdown. The server checks the account role, classroom enrollment, and exam deadline. MiniLM inference runs inside the FastAPI process, where student answers are compared with the reference answers.

The database stores accounts, sessions, classrooms, enrollments, exams, and attempts. An attempt keeps the submitted answers, model suggestions, and teacher-approved marks in separate fields so the review page can show the original suggestion alongside the final decision.

## Exam workflow

```mermaid
flowchart TD
    Draft["Teacher drafts questions, reference answers and maximum marks"]
    Open["Teacher opens the timed exam"]
    Write["Student answers questions and the page saves drafts"]
    Submit["Student submits or the exam closes with saved answers"]
    Score["SAE generates suggested marks from saved answers"]
    Review["Teacher checks answers, adjusts marks and confirms each submission"]
    Publish["Teacher publishes confirmed results"]
    History["Student sees final marks, feedback and saved answers"]

    Draft --> Open --> Write --> Submit --> Score --> Review --> Publish --> History
```

The server treats an exam as closed once its deadline passes or the teacher ends it. Opening **Review answers** triggers any missing model suggestions, including for attempts saved at the deadline. Publication requires confirmation of every submission. During an active exam, the page blocks clipboard events and drag-and-drop within the page.

## Machine learning and NLP

| Concept | How it is used |
| --- | --- |
| WordPiece tokenization | Splits student and reference text into subword tokens. Each input has a 256-token limit. |
| Pretrained Transformer inference | `all-MiniLM-L6-v2` encodes the context of each token using pretrained weights. Teacher corrections change the final marks stored for the exam. |
| Sentence embeddings | Attention-masked mean pooling averages the non-padding token vectors. L2 normalization turns each answer into a unit-length, 384-dimensional vector. |
| Cosine similarity | The dot product of the normalized vectors measures how closely the answers align in meaning, including when they use different words. |
| Rule-based mark calculation | A fixed scaling rule converts similarity to a suggested mark within the question's maximum. |
| Quantized inference | An 8-bit ONNX model runs on the server CPU. SAE caches the downloaded weights and processes student text on the server. |

For a scored answer, SAE uses the following rule. The scale starts at a similarity of `0.35` and reaches its upper bound at `0.87`.

```text
fraction = clamp((cosine_similarity - 0.35) / 0.52, 0, 1)
suggested_mark = round(maximum_marks * fraction)
```

**Example.** For a five-mark question, the reference “Water turns into a gas when it evaporates” and the submitted answer “Evaporation changes water from liquid to vapour” produced a cosine similarity of **0.783** and a suggested mark of **4/5**.

A blank answer receives a suggested zero. SAE flags truncated inputs and detected differences in negation for manual marking. Teachers can correct any suggestion before publishing. To evaluate the model, compare its suggested marks with independently assigned teacher marks on held-out questions. [MiniLM model card](https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2)

The `/practice` page and `POST /api/grade` retain the original **TF-IDF baseline** for comparison. It uses NLTK and WordNet lemmatization, weighted single words and two-word phrases, and cosine similarity.

## Technology stack

| Layer | Technologies |
| --- | --- |
| Web interface | Jinja2, HTML, CSS, JavaScript |
| Application server | Python 3.12, FastAPI, Pydantic, Uvicorn |
| Authentication | Argon2 password hashing, cookie-based sessions, teacher and student roles |
| Data storage | SQLAlchemy, SQLite for local use, PostgreSQL with psycopg for hosting |
| Semantic grading | MiniLM, Hugging Face Tokenizers, ONNX Runtime, NumPy |
| Practice grading baseline | NLTK, WordNet, TF-IDF |
| Development and testing | uv, unittest, FastAPI TestClient |

## Project structure

```text
sae_api/
├── pyproject.toml              Dependencies and Vercel entry point
├── uv.lock                     Locked package versions
├── sae_demo/
│   ├── app.py                  FastAPI entry point and practice API
│   ├── scoring.py              TF-IDF practice scorer
│   └── classroom/
│       ├── routes.py           Sign-in, registration and dashboards
│       ├── security.py         Passwords, sessions and role checks
│       ├── db.py               SQLAlchemy models and database setup
│       ├── exams.py            Exam deadlines and attempt handling
│       ├── teacher.py          Exam setup, review and publication
│       ├── student.py          Enrollment, autosave and results
│       ├── semantic.py         MiniLM inference and scoring
│       ├── manage.py           Database, teacher and model setup commands
│       ├── templates/          Jinja2 pages
│       └── static/             Stylesheets and browser scripts
└── tests/                     API, classroom workflow and model download tests
```

## Run locally

Install [uv](https://docs.astral.sh/uv/getting-started/installation/). From the folder that contains this README, change into `sae_api`, then initialize the local database and create your first teacher account.

```text
cd sae_api
uv python install 3.12
uv run --python 3.12 python -m sae_demo.classroom.manage init-db
uv run --python 3.12 python -m sae_demo.classroom.manage create-teacher --name "Your Name" --email "teacher@example.com"
uv run --python 3.12 python -m sae_demo.classroom.manage prepare-model
uv run --python 3.12 --with uvicorn python -m uvicorn sae_demo.app:app
```

Choose a password of at least 10 characters when the teacher command prompts you. Open `http://127.0.0.1:8000`, sign in with that account, create a classroom, and share its code. Students create their own accounts using **Create an account** on the sign-in page.

Keep your existing `sae_api/sae-classroom.sqlite3` database when updating the application to preserve your accounts, classrooms, and submissions. The `init-db` command creates missing tables. The `prepare-model` command downloads MiniLM on first use and prints a suggested mark for a sample answer. If review shows a model error, run `prepare-model` from `sae_api` and click **Retry suggestions** on the submission.

Use this command from `sae_api` to run the tests.

```text
uv run --python 3.12 --with httpx2 python -m unittest discover -s tests -v
```

## Deploy to Vercel

1. Import the GitHub repository into Vercel. Set **Root Directory** to `sae_api`, turn off **Include source files outside of the Root Directory**, and select the **FastAPI** preset.
2. In the project's **Storage** tab, connect a hosted PostgreSQL database such as Neon. In the Neon Console, open **Connect** and copy the full connection URL starting with `postgresql://`. If Neon shows a `psql` command, the URL is the part inside its quotes. [Neon on Vercel](https://vercel.com/marketplace/neon/neon)
3. In Vercel, open **Settings → Environment Variables** and set `SAE_DATABASE_URL` to the URL itself. Enable it for **Production**, or for **Preview** if that is the deployment you use. Keep the database connection string in your environment settings. [Vercel environment variables](https://vercel.com/docs/environment-variables/managing-environment-variables)
4. Initialize the same PostgreSQL database and branch using the commands below. Redeploy after saving the Vercel setting, open `/health` to verify the connection, and sign in with a teacher account created in the hosted database. [Vercel deployment guide](https://vercel.com/docs/deployments/managing-deployments)

### Initialize the hosted database from PowerShell

Run this block from `sae_api` using the same database connection configured in Vercel. The masked prompt accepts a PostgreSQL URL or a Neon `psql` command. The script extracts the URL and initializes the hosted tables.

```powershell
& {
    $saeDbSecret = Read-Host "Paste the Neon connection string" -AsSecureString
    $saeDbText = [System.Net.NetworkCredential]::new("", $saeDbSecret).Password
    $saeDbMatch = [regex]::Match($saeDbText, 'postgres(?:ql)?://[^\s''"]+')

    if (-not $saeDbMatch.Success) {
        throw "Copy the PostgreSQL connection URL from Neon Connect."
    }

    $env:SAE_DATABASE_URL = $saeDbMatch.Value
    uv run --python 3.12 python -m sae_demo.classroom.manage init-db
}
```

When you see **Classroom tables are ready**, use the same PowerShell window to create a teacher account for a new database.

```powershell
uv run --python 3.12 python -m sae_demo.classroom.manage create-teacher --name "Your Name" --email "teacher@example.com"
```

On Vercel, a **503** requesting `SAE_DATABASE_URL` means the PostgreSQL setting needs attention. A login error saying `relation "sae_accounts" does not exist` means the classroom tables need to be created in the database branch used by that deployment.

The default timezone is `Asia/Kolkata`. Set `SAE_TIMEZONE` to use another timezone. For self-hosting over HTTPS, set `SAE_COOKIE_SECURE=1`. Vercel enables secure cookies automatically.

Vercel instances cache model weights in temporary storage. On a host with persistent storage, set `SAE_MODEL_DIR` and run `prepare-model` before starting the service to avoid downloading weights during the first grading request.
