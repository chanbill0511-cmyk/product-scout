FROM node:20-alpine

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .
ARG BACKEND_INTERNAL_URL=http://backend:8000
ENV BACKEND_INTERNAL_URL=${BACKEND_INTERNAL_URL}
RUN npm run build

ENV NODE_ENV=production
CMD ["npm", "run", "start", "--", "--hostname", "0.0.0.0", "--port", "3000"]
