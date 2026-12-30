export const exponentialBackoff = (attempt: number): number => {
    return Math.min(60, 2 ** attempt);
};
