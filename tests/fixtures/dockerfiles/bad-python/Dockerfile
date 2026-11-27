FROM python:latest
MAINTAINER someone
ARG GITHUB_TOKEN
ENV DB_PASSWORD=changeme
WORKDIR /app
COPY . .
RUN apt-get update
RUN apt-get install -y build-essential libpq-dev
RUN pip install -r requirements.txt
RUN cd /app && python setup.py build
RUN curl -fsSL https://example.com/install.sh | sh
ADD config.ini /app/config.ini
RUN chown -R nobody /app
CMD python app.py
