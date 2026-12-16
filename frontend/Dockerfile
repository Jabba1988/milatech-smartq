# ============================================
# Stage 1: Development
# ============================================
FROM node:20-alpine AS development

WORKDIR /app

COPY package*.json ./
RUN npm ci

COPY . .

EXPOSE 3000

CMD ["npm", "run", "dev", "--", "--host", "0.0.0.0"]

# ============================================
# Stage 2: Build for production
# ============================================
FROM node:20-alpine AS builder

WORKDIR /app

COPY package*.json ./
# БЫЛО: npm ci --only=production
# СТАЛО: полная установка, devDependencies нужны для tsc и vite
RUN npm ci

COPY . .
RUN npm run build

# ============================================
# Stage 3: Production (nginx)
# ============================================
FROM nginx:1.25-alpine AS production

COPY --from=builder /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 80

CMD ["nginx", "-g", "daemon off;"]