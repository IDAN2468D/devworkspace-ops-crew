FROM nginx:1.27-alpine

COPY web/control-plane/nginx.conf /etc/nginx/conf.d/default.conf
COPY web/control-plane/index.html /usr/share/nginx/html/index.html
COPY web/control-plane/styles.css /usr/share/nginx/html/styles.css
COPY web/control-plane/app.js /usr/share/nginx/html/app.js
COPY web/control-plane/command_center.js /usr/share/nginx/html/command_center.js

EXPOSE 80
