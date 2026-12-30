import { exponentialBackoff as delay } from "./retry.js";
export function testDelay(): boolean {
    return delay(2) === 4;
}
