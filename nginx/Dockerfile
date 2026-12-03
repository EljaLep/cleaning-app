FROM nginx:1.27-alpine

ARG PORTAL=all

COPY nginx/portal.conf /etc/nginx/conf.d/default.conf
COPY index.html styles.css app.js app-utils.js calendar.js logo.png /usr/share/nginx/html/
RUN printf 'window.KOTOVA_PORTAL = "%s";\n' "$PORTAL" > /usr/share/nginx/html/portal-config.js

EXPOSE 80
