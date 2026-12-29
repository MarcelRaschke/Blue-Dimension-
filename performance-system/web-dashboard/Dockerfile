FROM node:18-bullseye AS builder

WORKDIR /app
COPY package*.json ./
RUN npm ci

COPY . .
RUN npm run build

FROM nginx:alpine
COPY --from=builder /app/build /usr/share/nginx/html
COPY default.conf.template /etc/nginx/templates/default.conf.template
COPY .env.example /etc/nginx/.env

# Als nginx-User muss der Entrypoint conf.d beschreiben und nginx seine
# Temp-Verzeichnisse anlegen können. Die mitgelieferte default.conf (Port 80)
# wird entfernt, weil der Entrypoint eine root-eigene Datei nicht überschreiben darf.
RUN rm -f /etc/nginx/conf.d/default.conf \
 && mkdir -p /var/cache/nginx \
 && chown -R nginx:nginx /etc/nginx/conf.d /var/cache/nginx

EXPOSE 3000
ENV NODE_ENV=production
ENV API_HOST=localhost:5000

# Nicht-root: PID-Datei nach /tmp, Port 3000 liegt über 1024
USER nginx
CMD ["nginx", "-g", "pid /tmp/nginx.pid; daemon off;"]
