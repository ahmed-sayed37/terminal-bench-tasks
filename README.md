<h1 align="center">🧪 Terminal-Bench Tasks</h1>

<p align="center">
I build tasks that test AI coding agents. The ones I make for companies are private, so this repo has tasks that I made from scratch to show how I work.
</p>

<p align="center">
  <a href="https://github.com/ahmed-sayed37/terminal-bench-tasks/actions/workflows/checks.yml"><img src="https://github.com/ahmed-sayed37/terminal-bench-tasks/actions/workflows/checks.yml/badge.svg" alt="Checks"/></a>
  <img src="https://img.shields.io/badge/Python-3776AB?logo=python&logoColor=white" alt="Python"/>
  <img src="https://img.shields.io/badge/Docker-2496ED?logo=docker&logoColor=white" alt="Docker"/>
  <img src="https://img.shields.io/badge/nginx-009639?logo=nginx&logoColor=white" alt="nginx"/>
  <img src="https://img.shields.io/badge/Gunicorn-499848?logo=gunicorn&logoColor=white" alt="Gunicorn"/>
  <img src="https://img.shields.io/badge/SQLite-003B57?logo=sqlite&logoColor=white" alt="SQLite"/>
  <img src="https://img.shields.io/badge/pytest-0A9EDC?logo=pytest&logoColor=white" alt="pytest"/>
</p>

## 👻 ghost-orders

A shop saves orders that its customers never see. The agent has to write a script that finds them every morning, before the warehouse ships something that nobody asked for.

This is how one of them happens:

```mermaid
sequenceDiagram
    actor Customer
    participant nginx
    participant app2
    participant app3
    participant Database
    Customer->>nginx: pays at 18:00:30
    nginx->>app2: checkout
    Note over app2: the payment is slow
    Note over nginx: gives up after 6 seconds
    nginx->>app3: the same checkout again
    app3->>Database: saves order 725043
    app3-->>nginx: page of order 725043
    nginx-->>Customer: page of order 725043
    app2->>Database: saves order 725051
    Note over app2,Database: nobody will ever see order 725051
```

### 🎒 What the agent gets

One day of the shop: 34,485 lines of nginx logs, the logs of three checkout servers, a database with 8,958 orders, the nginx config and the code of the checkout. It writes one script, and the tests run it on this day and on nine other days that the agent never saw.

### 🧩 Why it's hard

- 🔗 **Nothing links the logs.** nginx knows if a page arrived, but not which order was on it. The servers know the order, but not what happened to the page. Only the time is in both. The size of a page says how many items it has but not which ones, because every page also shows three random products.
- 🕰️ **The clocks are wrong.** On the hidden days a clock is two hours ahead, another one jumps in the middle of a rush and another one is corrected slowly for 26 minutes. The next line can be only 60 milliseconds away, so the script has to follow every clock very closely.
- ✂️ **nginx says OK about pages that were cut.** When gunicorn kills a worker in the middle of a page, nginx still writes 201 and OK.
- 🗄️ **Some orders are in no log.** Their worker was killed after it saved them, so they are only in the database.
- 🌙 **No two days are alike.** One hidden day has only 18 of these orders, and on another one a server is down from morning to night.
- 🤫 **A wrong script looks right.** It also prints a clean list, and nothing says that it's wrong.

### ✅ How I checked it

I wrote the reference solution and eleven more scripts that sound right but miss one thing. The tests accept only the first one:

| Script | Its idea | Right days |
|---|---|---|
| **Reference solution** | Follow the clock of every server from page to page | **10 of 10** |
| `forget_the_database` | An order that is in no log doesn't exist | 5 of 10 |
| `show_the_first_order` | A page that is shown again has the first order of the cart | 2 of 10 |
| `forget_the_clocks` | The time of the database and the number of items are enough | 1 of 10 |
| `one_error_for_each_quarter` | The clocks change, but not in a quarter of an hour | 1 of 10 |
| `one_error_for_each_clock` | The clocks are wrong, but always by the same amount | 1 of 10 |
| `count_the_error_pages` | nginx sent the whole answer, so the customer knows about the order | 1 of 10 |
| `believe_nginx` | nginx wrote OK, so the page was whole | 0 of 10 |
| `forget_the_cut_pages` | nginx wrote 201, so the customer has the page | 0 of 10 |
| `believe_the_clocks` | All the servers write the right time | 0 of 10 |
| `believe_the_servers` | The server wrote 201, so the customer got the page | 0 of 10 |
| `same_customer_same_total` | Two equal orders of one customer in ten minutes are the same order | 0 of 10 |

- The expected lists come from the simulation of the days and not from my solution.
- My solution was also exact on 2,000 random days, with random trouble and random clocks.
- I gave an earlier version to a strong model, and it passed. In its script I found a link between the logs that I had missed. Every photo has its own size, so the size of a page told which items were on it. This is why every page now has the three random products.
- I didn't want to guess what nginx and gunicorn write when something goes wrong. So [one of the checks](checks/real-servers/compare.py) runs the config and the code of the task with the real programs, and compares their lines with the simulated ones.

More about the task is in [its own readme](tasks/ghost-orders/README.md).

## 🚀 Try it

With [Harbor](https://www.harborframework.com), which runs Terminal-Bench:

```bash
harbor run -p tasks/ghost-orders -a oracle
```

Or run all the checks from the table. This needs only Docker and Python:

```bash
python checks/run_checks.py
```

## 📁 What's inside

```
tasks/ghost-orders/
├── instruction.md      what the agent reads
├── task.toml           time limits and settings
├── environment/        the files of the shop, and the simulation that makes them
├── solution/           the reference solution
└── tests/              ten days, nine of them hidden
checks/
├── run_checks.py       the table above
├── wrong_answers.py    the eleven wrong scripts
├── random_days.py      the solution on random days
└── real-servers/       the same shop with real nginx and gunicorn
```
