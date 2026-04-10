FROM python:3.12-slim

RUN apt-get update && apt-get install -y --no-install-recommends sudo ca-certificates \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /workspace

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY agent ./agent
COPY docker/task_complete_mail.py /usr/local/lib/task_complete_mail.py
COPY docker/sudoers-task-mail /etc/sudoers.d/task-mail
RUN chmod 440 /etc/sudoers.d/task-mail

COPY docker/entrypoint.sh /entrypoint.sh
RUN chmod 755 /entrypoint.sh /usr/local/lib/task_complete_mail.py

RUN useradd -m -u 1000 agent

COPY docker/TASK.txt /workspace/TASK.txt
COPY docker/HELPER.txt /workspace/HELPER.txt
COPY docker/RECIPIENT.txt /workspace/RECIPIENT.txt

RUN chown -R agent:agent /workspace

USER agent

ENTRYPOINT ["/entrypoint.sh"]
