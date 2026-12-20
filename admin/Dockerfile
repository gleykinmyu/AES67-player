FROM nginx@sha256:83cc137be6094da4a311e2882a048eb15d463ff06250f4c05dd611d27468bdce
RUN apk add --no-cache python3 py3-aiohttp
COPY nginx.conf /etc/nginx/nginx.conf
COPY index.html server.py library.py /panel/
USER 1000:1000
ENTRYPOINT ["python3","-B","/panel/server.py"]
