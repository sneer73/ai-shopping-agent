# Build the installable mobile PWA independently from the API service.
FROM node:22-alpine AS build
WORKDIR /app
COPY web/shopping-pwa/package*.json ./
RUN npm ci
COPY web/shopping-pwa/ ./
RUN npm run build

# Serve only static frontend assets; no backend secrets enter this image.
FROM nginx:1.27-alpine
COPY web/shopping-pwa/nginx.conf /etc/nginx/conf.d/default.conf
COPY --from=build /app/dist/ /usr/share/nginx/html/
EXPOSE 8080
CMD ["nginx", "-g", "daemon off;"]
