FROM nginx:1.27-alpine

COPY web/voice-pwa/nginx.conf /etc/nginx/conf.d/default.conf
COPY web/voice-pwa/index.html /usr/share/nginx/html/index.html
COPY web/voice-pwa/styles.css /usr/share/nginx/html/styles.css
COPY web/voice-pwa/app.js /usr/share/nginx/html/app.js
COPY web/voice-pwa/manifest.json /usr/share/nginx/html/manifest.json
COPY web/voice-pwa/icon.svg /usr/share/nginx/html/icon.svg

EXPOSE 80
